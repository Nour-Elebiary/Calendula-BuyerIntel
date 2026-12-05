"""CLI entry point (spec section 17): buyerintel <command>.

Commands are small, testable wrappers around library functions.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import typer

app = typer.Typer(
    name="buyerintel",
    help="Calendula Buyer Intel - personal buyer and market intelligence system.",
    no_args_is_help=True,
)


@app.callback()
def _main(ctx: typer.Context) -> None:
    """Common setup for every command (04_M9 rule 9): configure logging."""
    from buyerintel.logging_setup import setup_logging

    setup_logging()


@app.command()
def init() -> None:
    """Create the database schema and print project status."""
    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, init_db

    settings = load_settings()
    engine = get_engine(settings.db_url)
    init_db(engine)
    typer.echo(f"Database ready: {settings.db_url}")


@app.command()
def import_workbook(
    file: Path = typer.Argument(..., exists=True, readable=True, help="xlsx or csv file"),
    mapping: Path = typer.Argument(..., exists=True, readable=True, help="mapping YAML"),
    expo_name: str | None = typer.Option(None, help="Register rows under this expo"),
    expo_year: int | None = typer.Option(None, help="Expo edition year"),
) -> None:
    """Import an existing lead workbook idempotently (M0)."""
    from buyerintel.config import load_settings
    from buyerintel.connectors.importer import import_workbook
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    install_audit(type(session))
    session.info["audit_source"] = f"import:{mapping.stem}"
    try:
        stats = import_workbook(session, file, mapping, expo_name=expo_name, expo_year=expo_year)
        session.commit()
        typer.echo(stats.summary())
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("ingest-expo")
def ingest_expo_cmd(
    file: Path = typer.Argument(..., exists=True, readable=True, help="xlsx or csv exhibitor list"),
    map_name: str = typer.Argument(..., help="Expo map slug from config/expo_maps/"),
    expo_year: int | None = typer.Option(None, help="Edition year (overrides the map)"),
) -> None:
    """Ingest an exhibitor list idempotently through an expo map (M1)."""
    from buyerintel.config import load_settings
    from buyerintel.connectors.expos import ingest_expo
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    install_audit(type(session))
    session.info["audit_source"] = f"expo:{map_name}"
    try:
        result = ingest_expo(session, file, map_name, expo_year=expo_year)
        session.commit()
        typer.echo(
            f"rows={result['rows_total']} new={result['rows_new']} "
            f"duplicate={result['rows_duplicate']} "
            f"companies_created={result['companies_created']} "
            f"appearances={result['appearances_created']}"
        )
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command()
def dedupe() -> None:
    """Run the entity-resolution sweep over all companies (M1)."""
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.resolve import dedupe

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    install_audit(type(session))
    try:
        stats = dedupe.sweep(session)
        session.commit()
        typer.echo(
            f"pairs={stats['pairs']} merged={stats['merged']} linked={stats['linked']} "
            f"adjudicated={stats['adjudicated']} distinct={stats['distinct']}"
        )
        if stats["adjudicated"]:
            typer.echo(
                f"⚠ {stats['adjudicated']} borderline pairs await adjudication "
                "(recorded, not guessed)"
            )
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("seed-products")
def seed_products_cmd() -> None:
    """Upsert the 42-product catalog and its HS candidates (idempotent)."""
    from buyerintel.catalog import seed_hs, seed_products
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    install_audit(type(session))
    try:
        stats = seed_products(session)
        typer.echo(stats.summary())
        hs_stats = seed_hs(session)  # after products; unknown names are reported
        session.commit()
        typer.echo(hs_stats.summary())
        if hs_stats.skipped:
            typer.echo(f"HS codes skipped (no matching product): {hs_stats.skipped}")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _open_market_session():
    """Shared bootstrapping for market commands."""
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    install_audit(type(session))
    return session


@app.command("shipments-sunat")
def shipments_sunat(
    partida: str = typer.Argument(
        ..., help="The partida arancelaria (6-10 digits, e.g. 0909210000)."),
    fec_inicio: str = typer.Option(..., "--from",
                                   help="The numbering start (dd/mm/yyyy)."),
    fec_fin: str = typer.Option(..., "--to",
                                help="The numbering end (dd/mm/yyyy; ONE year)."),
) -> None:
    """The SUNAT detailed-import consulta (M10.9.11b.5, the BOL build
    order): the captured two-leg session flow. The states are honest:
    form_shell = the results leg needs the browser capture (the next
    step); error_page = the portal's own error. Never invented rows."""
    from buyerintel.shipments.sunat import sunat_import_query

    out = sunat_import_query(tipo="5", documento=partida,
                             fec_inicio=fec_inicio, fec_fin=fec_fin)
    typer.echo(f"state: {out['state']}")
    if out.get("note"):
        typer.echo(f"  note: {out['note']}")
    if out["state"] == "form_shell":
        typer.echo("  the rendered results capture (the browser leg) "
                   "is the next step - see the capture log")


@app.command("sunat-leads")
def sunat_leads(
    partida: str = typer.Argument(
        ..., help="The partida arancelaria (6-10 digits, e.g. 090962)."),
    fec_inicio: str = typer.Option(..., "--from",
                                   help="The numbering start (dd/mm/yyyy)."),
    fec_fin: str = typer.Option(..., "--to",
                                help="The numbering end (dd/mm/yyyy; <= 30 days)."),
    grupo: str = typer.Option(
        "1", "--grupo",
        help="The grouping: 1 IMPORTADOR (the leads), 4 ADUANA, 6 PAIS."),
) -> None:
    """The SUNAT tc=5 leads pull (M10.9.25): the partida view's
    importer rows (name + RUC + FOB + DUA count - the LIVE-verified
    contract) become Company candidates + Shipment evidence. The
    match-or-create is idempotent; a non-results state creates
    NOTHING."""
    from buyerintel.shipments.sunat_leads import sunat_leads as leads

    session = _open_market_session()
    try:
        out = leads(session, partida=partida, fec_inicio=fec_inicio,
                    fec_fin=fec_fin, grupo=grupo)
        session.commit()
    finally:
        session.close()
    typer.echo(f"state: {out['state']}  partida: {out['partida']}")
    if out["state"] == "results":
        typer.echo(f"  importers: {out['importers']}  "
                   f"companies created: {out['companies_created']}  "
                   f"shipment evidence rows: {out['shipments_created']}")
        for name in out["names"]:
            typer.echo(f"    - {name}")
    elif out.get("note"):
        typer.echo(f"  note: {out['note']}")


@app.command("sunat-availability")
def sunat_availability(
    months: int = typer.Option(
        13, "--months", min=1, max=61,
        help="How many 30-day windows to sweep (13 = ~the last year; "
             "61 reaches back to 2022-01)."),
    all_codes: bool = typer.Option(
        False, "--all",
        help="Every catalog partida (22, primary AND secondary) - the "
             "default is the primary codes only."),
    delay: float = typer.Option(
        1.2, "--delay", min=0,
        help="The polite seconds between consultas."),
) -> None:
    """The SUNAT availability sweep (M10.9.23/24): partida x month
    through the tc=5 DEDICATED partida view (the LIVE FIND: tc=14
    answers 0 rows for partida searches - the browser agrees). The
    map: importers + DUAs + FOB per month -> data/sunat_availability
    .json/.md. The full 5-year all-codes pass is ~1,300 consultas
    (~an hour at the polite delay)."""
    from buyerintel.shipments.sunat_probe import (
        DATA_DIR,
        probe_availability,
        render_availability_md,
    )

    report = probe_availability(months=months, delay_s=delay,
                                all_codes=all_codes)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "sunat_availability.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (DATA_DIR / "sunat_availability.md").write_text(
        render_availability_md(report), encoding="utf-8")
    typer.echo(f"queries: {report['queries']}  states: {report['states']}")
    ranked = sorted(report["partidas"].items(),
                    key=lambda kv: -kv[1]["total_duas"])
    for doc, info in ranked:
        if info["total_duas"]:
            typer.echo(f"  {doc}: {info['total_duas']} DUAs, "
                       f"US$ {info['total_fob_usd']:,.0f}, "
                       f"{info['months_with_rows']} months")
    typer.echo(f"map: {DATA_DIR / 'sunat_availability.md'}")


@app.command("shipments-scan")
def shipments_scan(
    hs: str = typer.Argument("all", help="An HS code or 'all' (every code with shipment history)."),
) -> None:
    """The SHIPMENTS_SCAN job (M10.9.11b.4, the BOL build order): per
    tracked HS code, diff the importer set - the new entrants become
    tagged leads into the SCORE flow, the supplier switches are
    detected, the competitor map (shipper-side) persists as a
    shipments_scan signal. Idempotent."""
    from buyerintel.shipments.scan import scan_all, scan_hs

    session = _open_market_session()
    try:
        results = scan_all(session) if hs.strip().lower() == "all" \
            else {hs: scan_hs(session, hs.strip())}
        for code, out in results.items():
            typer.echo(f"HS {code} ({out['prior_year']} -> {out['year']}):")
            typer.echo(f"  new entrants: {', '.join(out['new_entrants']) or '-'}")
            typer.echo(f"  dropped: {', '.join(out['dropped']) or '-'}")
            for sw in out["switches"]:
                typer.echo(f"  switch: {sw['name']}: "
                           f"{sw['from_shipper']} -> {sw['to_shipper']}")
            typer.echo(f"  score leads queued: {out['created_work']}")
        session.commit()
    finally:
        session.close()


@app.command("market-hs-table")
def market_hs_table(
    hs: str = typer.Argument(..., help="The HS code, e.g. 0909."),
    reporter: str = typer.Option("EGY", "--reporter", help="The reporting country code."),
    persist: bool = typer.Option(True, "--persist/--no-persist",
                                 help="Persist the table as hs_market signals (default on)."),
) -> None:
    """The HS market table (M10.9.11b.3, the BOL build order): size,
    unit values, growth, seasonality - computed from trade_flow and
    persisted as hs_market signals for the forecast + SCORE."""
    from buyerintel.market.hs_tables import hs_market_table, hs_seasonality, persist_hs_market

    session = _open_market_session()
    try:
        table = hs_market_table(session, hs, reporter=reporter)
        typer.echo(f"HS {hs} ({reporter}) - the market table:")
        for entry in table:
            typer.echo(
                f"  {entry['year']}: size ${entry['size_usd']} "
                f"| {entry['size_kg']} kg | unit ${entry['unit_value']}/kg "
                f"| growth {entry['growth_pct']}%")
        season = hs_seasonality(session, hs, reporter=reporter)
        peak = max((m for m in season if season[m] is not None),
                   key=lambda m: season[m], default=None)
        typer.echo(f"  seasonality: peak month {peak} "
                   f"({season[peak] if peak else None})")
        if persist:
            created = persist_hs_market(session, hs, reporter=reporter)
            session.commit()
            typer.echo(f"  persisted: {created} hs_market signal rows")
    finally:
        session.close()


@app.command("shipments-sources")
def shipments_sources() -> None:
    """The honest state of every shipment source (M10.9.11b.2, the BOL
    build order): the built ones, the disclosure-country portal stubs
    (verify_live - the live verification IS the fixture capture), and
    the CSV fallback."""
    from buyerintel.shipments.country_matrix import matrix_rows

    def _safe(text: str) -> str:
        # the Windows console may not carry the accented portal names
        # (cp1256 et al.) - sanitize the RENDER, never the data
        enc = sys.stdout.encoding or "utf-8"
        return text.encode(enc, errors="replace").decode(
            enc, errors="replace")

    rows = matrix_rows()
    for r in rows:
        typer.echo(
            _safe(f"{r['name']:12} [{r['state']}] {r['country']:4} "
                  f"{r['portal']}"))
        if r["what_is_needed"]:
            typer.echo(f"             needed: {r['what_is_needed']}")
    typer.echo(f"total: {len(rows)} sources")


@app.command("market-bulk")
def market_bulk(
    url: str = typer.Argument(...,
                              help="A bulk CSV/TSV URL (GATS, FAOSTAT "
                                   "bulk, any agency dataset)."),
    source: str = typer.Option("bulk", "--source",
                               help="The source tag for the audit trail."),
) -> None:
    """Bulk-dataset import (M10.9.11.4, the owner's adoption): one
    polite download -> trade_flow via the trademap importer's
    machinery (delimiter sniff, preamble skip, aliases, idempotent)."""
    from buyerintel.market.bulk import import_bulk_csv

    session = _open_market_session()
    try:
        stats = import_bulk_csv(session, url, source=source)
        session.commit()
        typer.echo(stats.summary())
        for err in stats.errors:
            typer.echo(f"  error: {err}")
    finally:
        session.close()


@app.command("market-gdelt")
def market_gdelt() -> None:
    """Fetch GDELT news-volume signals per product (M10.9.10): the free
    DOC 2.0 artlist API, one market_signal per product."""
    from buyerintel.market.signals import fetch_gdelt_news

    session = _open_market_session()
    try:
        stats = fetch_gdelt_news(session)
        session.commit()
        typer.echo(stats.summary())
        for err in stats.errors:
            typer.echo(f"  error: {err}")
    finally:
        session.close()


@app.command("market-comtrade")
def market_comtrade(
    years: str = typer.Option("", help="Comma-separated years (blank = config window)"),
    hs: str = typer.Option("", help="Comma-separated HS codes (blank = catalog codes)"),
    max_calls: int = typer.Option(0, help="Call budget (0 = config default)"),
) -> None:
    """Fetch Egypt trade flows from UN Comtrade into trade_flow (M2)."""
    from buyerintel.market.comtrade import fetch_comtrade

    session = _open_market_session()
    try:
        year_list = [int(y) for y in years.split(",") if y.strip()] or None
        hs_list = [c.strip() for c in hs.split(",") if c.strip()] or None
        stats = fetch_comtrade(
            session,
            years=year_list,
            hs_codes=hs_list,
            max_calls=max_calls or None,
        )
        session.commit()
        typer.echo(stats.summary())
        if stats.skipped:
            typer.echo(f"skipped: {stats.skipped}")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("market-comext")
def market_comext(
    years: str = typer.Option("", help="Comma-separated years (blank = 2023-2025)"),
    hs: str = typer.Option("", help="Comma-separated HS codes (blank = catalog codes)"),
) -> None:
    """Fetch EU27 import flows from Egypt via Eurostat Comext (M2)."""
    from buyerintel.market.comext import fetch_comext

    session = _open_market_session()
    try:
        year_list = [int(y) for y in years.split(",") if y.strip()] or None
        hs_list = [c.strip() for c in hs.split(",") if c.strip()] or None
        stats = fetch_comext(session, years=year_list, hs_codes=hs_list)
        session.commit()
        typer.echo(stats.summary())
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("market-signals")
def market_signals(
    no_trends: bool = typer.Option(False, help="Skip Google Trends (pytrends)"),
) -> None:
    """Collect demand signals: FX rates, PubMed counts, Google Trends (M2)."""
    from buyerintel.market.signals import fetch_signals

    session = _open_market_session()
    try:
        stats = fetch_signals(session, include_trends=not no_trends)
        session.commit()
        typer.echo(stats.summary())
        if stats.errors:
            typer.echo("errors:")
            for err in stats.errors:
                typer.echo(f"  - {err}")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("market-trademap")
def market_trademap(
    file: Path = typer.Argument(..., exists=True, readable=True, help="ITC Trade Map CSV export"),
) -> None:
    """Import a user-downloaded ITC Trade Map CSV into trade_flow (M2)."""
    from buyerintel.market.trademap import import_trademap_csv

    session = _open_market_session()
    try:
        stats = import_trademap_csv(session, file)
        session.commit()
        typer.echo(stats.summary())
        if stats.skipped:
            typer.echo(f"skipped rows: {len(stats.skipped)}")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("search-selftest")
def search_selftest(
    engine: str = typer.Option(None, "--engine", help="One engine only."),
    heal: bool = typer.Option(
        False, "--heal", help="After the selftests, run the self-healing "
        "pass (M10.A.8, 17.6): 2 failure events in 24h mark an engine "
        "parser_pending (the router skips it), recapture its pages into "
        "tests/fixtures/search/regress/, write the repair ticket in "
        "docs/M10_REPAIRS.md and send one notification."),
) -> None:
    """Run one fixed harmless query per ENABLED search engine and report
    ok / blocked / parse_failed / unverified with the reason, writing a
    `search_run` per engine (04_M9 s8.7, task M9.5.6; separate from
    search-test, which routes one typed query). Disabled engines are
    reported as disabled (or unverified when they have no fixture) without
    touching the network.
    """
    from datetime import UTC, datetime

    from buyerintel.config import load_settings, load_yaml
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.db.models import SearchRun
    from buyerintel.search.adapters import ADAPTER_CLASSES, get_adapter
    from buyerintel.search.adapters.unverified import UnverifiedAdapter

    names = [engine] if engine else list(ADAPTER_CLASSES)
    unknown = [n for n in names if n not in ADAPTER_CLASSES]
    if unknown:
        typer.echo(f"unknown engine(s): {', '.join(unknown)}")
        raise typer.Exit(1)

    engines = load_yaml("engines.yaml").get("engines") or {}
    init_db(get_engine(load_settings().db_url))
    session = get_session(load_settings().db_url)
    try:
        for name in names:
            adapter = get_adapter(name)
            enabled = bool((engines.get(name) or {}).get("enabled"))
            if not enabled:
                status = "disabled"
                detail = "disabled in engines.yaml"
                if isinstance(adapter, UnverifiedAdapter):
                    # no network - the shared unverified selftest is static
                    probe = adapter.selftest()
                    status, detail = "unverified", probe.detail
                    session.add(
                        SearchRun(
                            engine=name,
                            query=None,
                            started_at=datetime.now(UTC),
                            ok=False,
                            result_count=0,
                            error=detail,
                        )
                    )
                typer.echo(f"{name}: {status}: {detail}")
                continue
            if adapter is None:
                typer.echo(f"{name}: no adapter")
                continue
            try:
                result = adapter.selftest()
            except Exception as exc:  # noqa: BLE001 - report, never crash
                typer.echo(f"{name}: error: {exc}")
                continue
            status = getattr(result, "status", "") or ("ok" if result.ok else "fail")
            typer.echo(f"{name}: {status}: {result.detail}")
            session.add(
                SearchRun(
                    engine=name,
                    query=f"selftest ({name})",
                    started_at=datetime.now(UTC),
                    ok=result.ok,
                    result_count=getattr(result, "result_count", 0),
                    error=None if result.ok else result.detail,
                )
            )
        session.commit()
        if heal:
            from buyerintel.search.health import health_pass

            healed = health_pass(session)
            for engine in healed["pending"]:
                typer.echo(f"self-heal: {engine} marked parser_pending "
                           "(the router skips it; the repair ticket is in "
                           "docs/M10_REPAIRS.md)")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("search-test")
def search_test(
    query: str = typer.Argument(..., help="Search query to route"),
    country: str | None = typer.Option(None, help="ISO3 country for engine hints"),
) -> None:
    """Run one query through the search router and print results (M3)."""
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.search.router import SearchRouter

    init_db(get_engine(load_settings().db_url))
    session = get_session(load_settings().db_url)
    install_audit(type(session))
    try:
        results, stats = SearchRouter(session).search(query, country=country)
        session.commit()
        typer.echo(stats.summary())
        for r in results[:10]:
            typer.echo(f"[{r.engine}] {r.title} - {r.url}")
        if stats.unhealthy:
            typer.echo(f"⚠ engines blocked/unhealthy: {stats.unhealthy}")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("enrich")
def enrich(
    limit: int | None = typer.Option(None, help="Max companies to process (None = whole queue)"),
    tier: int | None = typer.Option(None, help="Only this tier"),
    company_id: int | None = typer.Option(None, help="Run a single company"),
) -> None:
    """DEVELOPER command (M9.8) - the M4-era manual run of the
    progressive enrichment S0-S4, resumable. PRODUCTION enrichment runs
    through the pipeline jobs (ENRICH_LIGHT / ENRICH_DEEP / SCORE / PEOPLE
    via `buyerintel work` and the scheduler), not through this."""
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.enrich.engine import EnrichEngine
    from buyerintel.llm.router import LLMRouter
    from buyerintel.search.router import SearchRouter

    init_db(get_engine(load_settings().db_url))
    session = get_session(load_settings().db_url)
    install_audit(type(session))
    try:
        tiers = [tier] if tier is not None else None
        engine = EnrichEngine(session, llm=LLMRouter(session), search=SearchRouter(session))
        if company_id is not None:
            from sqlalchemy import select as _select

            from buyerintel.db.models import Company as _Company

            target = session.scalar(_select(_Company).where(_Company.id == company_id))
            if target is None:
                typer.echo(f"no company {company_id}")
                raise typer.Exit(1)
            engine.run_company(target)
            session.commit()
        else:
            engine.run(limit=limit, tiers=tiers)
            session.commit()
        typer.echo(engine.stats.summary())
        for error in engine.stats.errors[:10]:
            typer.echo(f"error: {error}")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("enrich-status")
def enrich_status() -> None:
    """Coverage meter per tier (enriched / total) (M4)."""
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.enrich.engine import coverage

    init_db(get_engine(load_settings().db_url))
    session = get_session(load_settings().db_url)
    install_audit(type(session))
    try:
        session.commit()
        rows = coverage(session)
        if not rows:
            typer.echo("no companies yet")
        for row in rows:
            typer.echo(
                f"tier {row['tier']}: enriched {row['enriched']}/{row['total']} "
                f"({row['coverage']:.0%})"
            )
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("llm-test")
def llm_test(
    prompt: str = typer.Argument(..., help="Prompt to send"),
    task: str = typer.Option("default", help="Task from providers.yaml task_routing"),
) -> None:
    """Send one prompt through the LLM router (cache + fallback chain) (M3)."""
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.llm.router import LLMRouter

    init_db(get_engine(load_settings().db_url))
    session = get_session(load_settings().db_url)
    install_audit(type(session))
    try:
        router = LLMRouter(session)
        text = router.complete(prompt, task=task)
        session.commit()
        typer.echo(router.stats.summary())
        typer.echo(text[:2000])
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("llm-health")
def llm_health() -> None:
    """Print per-provider LLM router health, quotas and cache stats (M3)."""
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.llm.router import LLMRouter

    init_db(get_engine(load_settings().db_url))
    session = get_session(load_settings().db_url)
    install_audit(type(session))
    try:
        router = LLMRouter(session)
        session.commit()
        typer.echo(router.stats.summary())
        for row in router.health():
            flags = []
            if not row["enabled"]:
                flags.append("disabled")
            if not row["has_key"]:
                flags.append("no-key")
            if row["cooling_down"]:
                flags.append("cooling")
            typer.echo(
                f"{row['provider']:12} enabled={row['enabled']} "
                f"key={'Y' if row['has_key'] else 'N'} "
                f"day_calls={row['day_calls']} day_tokens={row['day_tokens']} "
                f"fails={row['consecutive_failures']} {' '.join(flags)}"
            )
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("llm-sync-catalog")
def llm_sync_catalog() -> None:
    """Sync the provider catalog from mnfst/awesome-free-llm-apis (M3)."""
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.llm.catalog import sync_catalog

    init_db(get_engine(load_settings().db_url))
    session = get_session(load_settings().db_url)
    install_audit(type(session))
    try:
        report = sync_catalog()
        session.commit()
        typer.echo(f"fetched_entries={report['fetched_entries']}")
        typer.echo(f"matched={report['matched']}")
        typer.echo(f"new={report['new']}")
        typer.echo(f"quota_updates={report['quota_updates']}")
        typer.echo("Snapshot saved to data/llm_catalog_snapshot.json (providers.yaml untouched).")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("db-upgrade")
def db_upgrade() -> None:
    """Migrate the database to the head revision (04_M9 s4.2)."""
    from buyerintel.config import load_settings
    from buyerintel.db.engine import upgrade_head

    revision = upgrade_head(load_settings().db_url)
    typer.echo(f"at revision: {revision or '(none)'}")


@app.command("db-status")
def db_status() -> None:
    """Print the current and pending alembic revisions (04_M9 s4.2)."""
    from buyerintel.config import load_settings
    from buyerintel.db.engine import current_revision, pending_revisions

    url = load_settings().db_url
    current = current_revision(url)
    pending = pending_revisions(url)
    typer.echo(f"current: {current or '(none)'}")
    if pending:
        typer.echo(f"pending: {len(pending)}: {', '.join(pending)}")
    else:
        typer.echo("pending: 0")


@app.command("canary")
def canary(
    online: bool = typer.Option(
        False, "--online", help="Also re-probe up to 3 active sources (network)."
    ),
    sites_dir: Path = typer.Option(
        None, "--sites-dir", help="Recipes directory (default config/sites)."
    ),
) -> None:
    """Re-run every hand recipe against its saved fixture (offline, must
    always pass) and - with --online - re-probe up to 3 active sources,
    reporting any whose rows dropped under half of last_rows (04_M9 s7.7,
    task M9.7.1). Writes data/canary.json for the System page; exits 1 on
    failures. The nightly schedule runs this offline (M9.7.2); network
    probing is an explicit opt-in flag.
    """
    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.sources import canary

    report = canary.run_offline(sites_dir=sites_dir)
    if online:
        init_db(get_engine(load_settings().db_url))
        session = get_session(load_settings().db_url)
        try:
            report["online"] = canary.run_online_probe(session)
            session.commit()
        finally:
            session.close()
    canary.save_report(report)

    typer.echo(
        f"canary: checked {report['checked']} passed {report['passed']} failed {report['failed']}"
    )
    if online:
        typer.echo(f"online: probed {len(report['online'])}")
    for r in report["results"]:
        mark = "ok  " if r["ok"] else "FAIL"
        typer.echo(
            f"  {mark} {r['recipe']} ({r['host']}) rows={r['rows']} "
            f"winner={r['winner'] or '-'}"
            + (" notes: " + "; ".join(r["notes"]) if r["notes"] else "")
        )
    for s_ in report["skipped"]:
        typer.echo(f"  skip {s_['recipe']}: {s_['reason']}")
    for o in report["online"]:
        mark = "ok  " if o["ok"] and not o["dropped"] else "FAIL"
        typer.echo(
            f"  {mark} probe {o['name'] or o['url']} rows={o['rows_found']} "
            f"(last_rows {o['last_rows']})"
        )
    if report["failed"] or any(o["dropped"] or not o["ok"] for o in report["online"]):
        raise typer.Exit(1)


@app.command("backup")
def backup() -> None:
    """Copy the database into data/backups/YYYYMMDD-HHMM.db, keep the newest 14."""
    from buyerintel.config import load_settings
    from buyerintel.db.engine import backup_database

    target = backup_database(load_settings().db_url)
    typer.echo(f"backup written: {target}")


@app.command()
def work(
    once: bool = typer.Option(False, "--once", help="Drain the queue once, then exit."),
    max_jobs: int = typer.Option(None, "--max-jobs", help="Stop after N jobs."),
    max_idle: int = typer.Option(
        None, "--max-idle", help="Exit after SECONDS without claimable work."
    ),
    types: str = typer.Option(None, "--types", help="Comma-separated job types."),
    concurrency: int = typer.Option(1, "--concurrency", help="Worker threads."),
) -> None:
    """Run the pipeline worker (04_M9 s6.1, task M9.1.6).

    Without --once the worker polls every 2 seconds until stopped.
    """
    import buyerintel.imports.batch  # noqa: F401 - registers IMPORT_FILE
    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.pipeline.worker import default_worker_id, run_worker

    init_db(get_engine(load_settings().db_url))
    job_types = [t.strip() for t in types.split(",") if t.strip()] if types else None
    stats = run_worker(
        get_session,
        worker_id=default_worker_id(),
        once=once,
        max_jobs=max_jobs,
        types=job_types,
        concurrency=max(1, concurrency),
        max_idle=float(max_idle) if max_idle is not None else None,
    )
    typer.echo(
        f"worker finished: processed={stats['processed']} done={stats['done']} "
        f"retried={stats['retried']} deferred={stats['deferred']} "
        f"dead={stats['dead']}"
    )


@app.command("import")
def import_file(
    file: Path = typer.Argument(
        ..., exists=True, readable=True, help="csv, tsv, txt, xlsx or xlsm file"
    ),
    yes: bool = typer.Option(False, "--yes", help="Skip the confirmation step."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Parse and report only; import nothing."),
    sheet: str | None = typer.Option(None, "--sheet", help="Only process this sheet (xlsx)."),
    label: str | None = typer.Option(None, "--label", help="A label for the batch."),
    expo_name: str | None = typer.Option(None, "--expo", help="Register rows under this expo."),
    expo_year: int | None = typer.Option(None, "--year", help="Expo edition year."),
    mapping: Path | None = typer.Option(
        None, "--mapping", help="Legacy YAML mapping: use the M0 importer path unchanged."
    ),
    no_enqueue: bool = typer.Option(False, "--no-enqueue", help="Import without queueing jobs."),
) -> None:
    """Import a user-chosen file through Door C (04_M9 s9.1, task M9.2.4)."""
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    install_audit(type(session))
    session.info["audit_source"] = "import"
    try:
        if mapping is not None:
            from buyerintel.connectors.importer import import_workbook

            stats = import_workbook(
                session, file, mapping, expo_name=expo_name, expo_year=expo_year
            )
            session.commit()
            typer.echo(stats.summary())
            return
        from buyerintel.imports.batch import prepare_import, run_import_batch
        from buyerintel.intake.config import load_intake_config

        config = load_intake_config()
        prep = prepare_import(session, file, label=label, sheet=sheet, config=config)
        _echo_preview(prep)
        if dry_run:
            session.commit()  # keep the parsed batch bookkeeping
            typer.echo("dry run: nothing imported")
            return
        confirmed = yes or (
            prep.confidence >= config.import_config.auto_confirm_threshold and prep.has_name
        )
        if not confirmed:
            session.commit()
            typer.echo(
                f"confidence {prep.confidence:.2f} is below the auto-confirm "
                "threshold or no name column was found; check the preview "
                "above and re-run with --yes to import anyway"
            )
            return
        expo = (expo_name, expo_year) if expo_name else None
        result = run_import_batch(
            session, prep.batch, expo=expo, config=config, enqueue=not no_enqueue
        )
        typer.echo(
            f"rows={result['rows']} created={result['created']} "
            f"merged={result['merged']} skipped={result['skipped']} "
            f"errors={result['errors']} enqueued={result['enqueued']}"
        )
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _echo_preview(prep) -> None:
    """The s9.5-style preview: per-part mapping, roles and confidence."""
    from buyerintel.cli import typer

    for part, proposal in zip(prep.parts, prep.proposals, strict=False):
        typer.echo(f"{part.label}: header row {part.header_row}, {len(part.rows)} rows")
        for header in part.header:
            entry = proposal.columns.get(header)
            if entry is not None:
                typer.echo(
                    f"  {header} -> {entry['role']} ({entry['score']:.2f}, {entry['method']})"
                )
            else:
                typer.echo(f"  {header} -> unmapped")
        typer.echo(f"  confidence {proposal.confidence:.2f}")


@app.command("sources-harvest-pdf")
def sources_harvest_pdf(
    url: str = typer.Argument(..., help="A PDF list URL (exhibitor catalog, member directory)."),
    column: int = typer.Option(0, "--column",
                               help="The table column the company names live in (0-based)."),
    max_companies: int = typer.Option(200, "--max",
                                      help="The per-run company budget."),
) -> None:
    """PDF-list harvesting (M10.9.11.3, the owner's adoption): one PDF
    -> the text/tables extracted (pdfplumber) -> the company names into
    the Company table (match-or-create; re-runs dedupe)."""
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.sources.pdf_lists import harvest_pdf_list

    settings = load_settings()
    get_engine(settings.db_url)
    init_db(settings.db_url)
    install_audit(settings.db_url)
    session = get_session(settings.db_url)
    try:
        out = harvest_pdf_list(session, url, column=column,
                               max_companies=max_companies)
        session.commit()
        typer.echo(
            f"pages: {out['pages']}, rows seen: {out['rows_seen']}, "
            f"created: {out['created']}, matched: {out['matched']}")
        for err in out["errors"]:
            typer.echo(f"  error: {err}")
    finally:
        session.close()


@app.command("sources-discover-cdx")
def sources_discover_cdx(
    domain: str = typer.Argument(..., help="A domain, e.g. messe-frankfurt.de"),
    path_glob: str = typer.Option("*", "--path",
                                  help="The path glob, e.g. 'exhibitors*'"),
    include: str = typer.Option("", "--include",
                                help="Extra fnmatch include patterns."),
    exclude: str = typer.Option("", "--exclude",
                                help="fnmatch patterns to drop."),
    max_urls: int = typer.Option(200, "--max",
                                 help="The CDX row limit."),
) -> None:
    """Wayback CDX discovery (M10.9.11.2, the owner's adoption): EVERY
    URL ever captured for the domain - dead sites included. Only the
    200 text/html captures become Source rows (discovered_via='cdx')."""
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.sources.discover import discover_cdx

    settings = load_settings()
    get_engine(settings.db_url)
    init_db(settings.db_url)
    install_audit(settings.db_url)
    session = get_session(settings.db_url)
    try:
        out = discover_cdx(
            session, domain, path_glob=path_glob,
            include=tuple(p for p in include.split(",") if p.strip()),
            exclude=tuple(p for p in exclude.split(",") if p.strip()),
            limit=max_urls)
        session.commit()
        typer.echo(
            f"pages seen: {out['pages_seen']}, added: {out['added']}")
        for err in out["errors"]:
            typer.echo(f"  error: {err}")
    finally:
        session.close()


@app.command("sources-discover")
def sources_discover(
    sitemap_url: str = typer.Argument(..., help="A sitemap.xml (or index) URL."),
    include: str = typer.Option("", "--include",
                                help="fnmatch patterns, comma-separated "
                                     "(e.g. '*exhibitor*,*member*'); blank = all pages"),
    exclude: str = typer.Option("", "--exclude",
                                help="fnmatch patterns to drop"),
    max_urls: int = typer.Option(500, "--max",
                                 help="The per-run URL budget."),
    kind: str | None = typer.Option(None, "--kind",
                                    help="expo, directory, association, chamber, "
                                         "marketplace or other."),
) -> None:
    """Sitemap URL discovery (M10.9.11.1, the owner's adoption): ONE
    fetch per domain yields every list page into the Source registry
    (discovered_via='sitemap') - no search engine, no key, no quota."""
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.sources.discover import discover_sitemap

    settings = load_settings()
    get_engine(settings.db_url)
    init_db(settings.db_url)
    install_audit(settings.db_url)
    session = get_session(settings.db_url)
    try:
        out = discover_sitemap(
            session, sitemap_url,
            include=tuple(p for p in include.split(",") if p.strip()),
            exclude=tuple(p for p in exclude.split(",") if p.strip()),
            max_urls=max_urls, kind=kind)
        session.commit()
        typer.echo(
            f"pages seen: {out['pages_seen']}, added: {out['added']}, "
            f"child sitemaps: {out['children']}")
        for err in out["errors"]:
            typer.echo(f"  error: {err}")
    finally:
        session.close()


@app.command("sources-add")
def sources_add(
    urls: list[str] = typer.Argument(..., help="One URL or a list of URLs."),
    kind: str | None = typer.Option(
        None,
        "--kind",
        help="expo, directory, association, chamber, "
        "marketplace or other (classified later when omitted).",
    ),
    name: str | None = typer.Option(None, "--name", help="A name for the source."),
    country: str | None = typer.Option(None, "--country", help="Where known."),
) -> None:
    """Paste URLs into the registry manually (04_M9 s7.2 method 5, M9.3.4).

    Adding the same URL twice (tracking query, different case) updates the
    one existing row. Probing starts with M9.3.5 (SOURCE_PROBE).
    """
    from sqlalchemy import func, select

    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.db.models import Source
    from buyerintel.sources.registry import KINDS, normalize_source_url, upsert_source

    if kind is not None and kind not in KINDS:
        raise typer.BadParameter(f"kind must be one of: {', '.join(KINDS)}")
    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    install_audit(type(session))
    session.info["audit_source"] = "sources-add"
    try:
        existing_ids: dict[int, str] = {}
        for raw in urls:
            was_there = session.scalar(
                select(Source).where(func.lower(Source.url) == normalize_source_url(raw).lower())
            )
            row = upsert_source(
                session, raw, kind=kind, name=name, country=country, discovered_via="manual"
            )
            verb = "updated" if was_there is not None else "created"
            existing_ids[row.id] = row.url
            typer.echo(f"{verb} #{row.id} {row.url}")
        session.commit()
        typer.echo(f"sources: {len(existing_ids)} distinct URL(s)")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("sources-list")
def sources_list(
    kind: str | None = typer.Option(None, "--kind", help="Filter by kind."),
    status: str | None = typer.Option(None, "--status", help="Filter by status."),
) -> None:
    """List the source registry (04_M9 s7.2, M9.3.4)."""
    from sqlalchemy import select

    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_session
    from buyerintel.db.models import Source

    settings = load_settings()
    session = get_session(settings.db_url)
    try:
        q = select(Source).order_by(Source.id)
        if kind:
            q = q.where(Source.kind == kind)
        if status:
            q = q.where(Source.status == status)
        rows = session.scalars(q).all()
        if not rows:
            typer.echo("no sources (add some with: buyerintel sources-add URL...)")
            return
        typer.echo("id  status  kind  via  name  url")
        for r in rows:
            typer.echo(
                f"{r.id}  {r.status or ''}  {r.kind or ''}  "
                f"{r.discovered_via or ''}  {r.name or ''}  {r.url}"
            )
        typer.echo(f"total: {len(rows)}")
    finally:
        session.close()


@app.command("sources-seed")
def sources_seed() -> None:
    """Seed the registry from existing knowledge and search (04_M9 s7.2
    methods 1 + 5): the stems migration once, then the name-to-official-
    site searches - for every URL-less expo, the query `<name> official
    site exhibitors` (class expo_page); the top result becomes the source
    and sets `expo.website` ONLY when verified (page loads, title/h1 has
    at least half of the name's tokens). Unverified names stay
    status='unknown' - never write a URL from memory (task M9.5.7).
    """
    import buyerintel.pipeline.jobs.door_b  # noqa: F401 - registers SEARCH_RUN/SOURCE_SEED
    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_session, upgrade_head
    from buyerintel.db.models import Expo
    from buyerintel.sources.expo_sites import find_expo_sites

    settings = load_settings()
    revision = upgrade_head(settings.db_url)
    session = get_session(settings.db_url)
    try:
        from sqlalchemy import func, select

        total = session.scalar(select(func.count()).select_from(Expo)) or 0
        typer.echo(f"at revision: {revision or '(none)'}")
        typer.echo(f"expo rows seeded from config/expo_maps; total: {total}")
        summary = find_expo_sites(session)
        session.commit()
        typer.echo(
            f"official-site searches: verified={summary['verified']} "
            f"unverified={summary['unverified']}"
        )
    finally:
        session.close()


@app.command("pipeline-kickstart")
def pipeline_kickstart(
    limit: int = typer.Option(None, "--limit", help="Max companies this run."),
) -> None:
    """Enqueue ENRICH_LIGHT / SCORE / PEOPLE for every company with
    pending `company_stage` rows (04_M9 s4.4 + s6.4, task M9.4.6) - the
    post-migration kickstart (M9.4.6). Delegates to the pipeline_sweep
    scheduler task, so the rules (pending stages only, PEOPLE for tiers
    1-2, dedupe) live in exactly one place.
    """
    import buyerintel.imports.batch  # noqa: F401 - registers IMPORT_FILE
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.sched.tasks import TASKS

    init_db(get_engine(load_settings().db_url))
    session = get_session(load_settings().db_url)
    install_audit(type(session))
    try:
        params = {"limit": limit} if limit is not None else {}
        summary = TASKS["pipeline_sweep"](session, **params)
        session.commit()
        typer.echo(f"kickstart: {summary}")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("pipeline-status")
def pipeline_status() -> None:
    """Counts per job type and status (04_M9 s11, task M9.1.6)."""
    from sqlalchemy import func, select

    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.db.models import WorkItem

    init_db(get_engine(load_settings().db_url))
    session = get_session()
    try:
        rows = session.execute(
            select(WorkItem.job_type, WorkItem.status, func.count())
            .group_by(WorkItem.job_type, WorkItem.status)
            .order_by(WorkItem.job_type, WorkItem.status)
        ).all()
        typer.echo("job_type        status    count")
        for job_type, status, count in rows:
            typer.echo(f"{job_type:<16}{status:<10}{count}")
        queued = sum(c for _, s, c in rows if s == "queued")
        running = sum(c for _, s, c in rows if s == "running")
        dead = sum(c for _, s, c in rows if s == "dead")
        typer.echo(f"queued: {queued}  running: {running}  dead: {dead}")
    finally:
        session.close()


@app.command("jobs")
def jobs_list() -> None:
    """List scheduler jobs with last-run status (config/schedules.yaml + job table)."""
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.sched import runner

    s = load_settings()
    init_db(get_engine(s.db_url))
    session = get_session(s.db_url)
    install_audit(type(session))
    try:
        runner.seed_jobs(session)
        session.commit()
        rows = runner.list_jobs(session)
    finally:
        session.close()
    if not rows:
        typer.echo("No jobs configured (config/schedules.yaml).")
        return
    for row in rows:
        state = "enabled" if row["enabled"] else "PAUSED"
        last = f" last={row['last_run']} ({row['last_status']})" if row["last_run"] else ""
        typer.echo(f"{row['job_id']}  cron='{row['cron']}' task={row['task']} [{state}]{last}")


def _jobs_state(job_id: str, enabled: bool) -> None:
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.sched import runner

    s = load_settings()
    init_db(get_engine(s.db_url))
    session = get_session(s.db_url)
    install_audit(type(session))
    try:
        (runner.resume if enabled else runner.pause)(session, job_id)
        session.commit()
        typer.echo(f"{job_id}: {'resumed' if enabled else 'paused'}")
    except LookupError as exc:
        typer.echo(str(exc))
        raise typer.Exit(1) from exc
    finally:
        session.close()


@app.command("jobs-pause")
def jobs_pause(job_id: str = typer.Argument(...)) -> None:
    """Pause a scheduler job."""
    _jobs_state(job_id, False)


@app.command("jobs-resume")
def jobs_resume(job_id: str = typer.Argument(...)) -> None:
    """Resume a paused scheduler job."""
    _jobs_state(job_id, True)


@app.command("jobs-import")
def jobs_import(
    file: str = typer.Argument(..., help="CSV of schedules: id,cron,task,enabled,retries"),
) -> None:
    """Import schedules from a CSV (optional spec feature)."""
    import csv

    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.sched import runner

    with open(file, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    specs = [
        {
            "id": r["id"],
            "cron": r.get("cron"),
            "task": r.get("task"),
            "enabled": str(r.get("enabled", "true")).lower() != "false",
            "retries": int(r.get("retries") or 0),
        }
        for r in rows
        if r.get("id")
    ]
    s = load_settings()
    init_db(get_engine(s.db_url))
    session = get_session(s.db_url)
    install_audit(type(session))
    try:
        result = runner.seed_jobs(session, config={"jobs": specs})
        session.commit()
        typer.echo(f"imported={result['total']} new={result['created']}")
    finally:
        session.close()


@app.command()
def run(job_id: str = typer.Argument(..., help="Job id from config/schedules.yaml")) -> None:
    """Run a scheduler job once, right now."""
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.sched import runner

    s = load_settings()
    init_db(get_engine(s.db_url))
    session = get_session(s.db_url)
    install_audit(type(session))
    try:
        from sqlalchemy import select as _select

        from buyerintel.db.models import Job

        runner.seed_jobs(session)
        job = session.scalar(_select(Job).where(Job.job_id == job_id))
        if job is None:
            typer.echo(f"job {job_id!r} not found (buyerintel jobs list)")
            raise typer.Exit(1)
        job_run = runner.run_job(session, job)
        session.commit()
        typer.echo(f"{job_id}: {job_run.status}" + (f" - {job_run.error}" if job_run.error else ""))
        if job_run.status == "error":
            raise typer.Exit(1)
    finally:
        session.close()


@app.command("catchup")
def catchup() -> None:
    """Run missed (coalesced) jobs now - the startup misfire path."""
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.sched import runner

    s = load_settings()
    init_db(get_engine(s.db_url))
    session = get_session(s.db_url)
    install_audit(type(session))
    try:
        missed = runner.missed_jobs(session)
        if not missed:
            typer.echo("no missed jobs within the grace window")
            return
        typer.echo(f"missed: {missed}")
        for job_id in runner.startup_catchup(session):
            typer.echo(f"ran {job_id}")
    finally:
        session.close()


@app.command("scheduler")
def scheduler() -> None:
    """Run the built-in APScheduler loop (SQLite job store, catch-up on start)."""
    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.sched import runner

    s = load_settings()
    init_db(get_engine(s.db_url))
    session = get_session(s.db_url)
    try:
        caught_up = runner.startup_catchup(session)
        if caught_up:
            typer.echo(f"catch-up ran: {caught_up}")
    finally:
        session.close()
    typer.echo("scheduler running (Ctrl+C to stop)")
    runner.serve_forever(db_url=load_settings().db_url)


@app.command()
def serve(host: str = typer.Option("127.0.0.1"), port: int = typer.Option(8501)) -> None:
    """Start the local Streamlit UI (Market Intelligence at M2, full UI at M8)."""
    import subprocess
    import sys

    app_path = Path(__file__).parent / "ui" / "app.py"
    cmd = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(app_path),
        "--server.address",
        host,
        "--server.port",
        str(port),
        "--server.headless",
        "true",
    ]
    typer.echo(f"UI starting on http://{host}:{port} (Ctrl+C to stop)")
    raise typer.Exit(subprocess.call(cmd))


@app.command("score-run")
def score_run(
    limit: int | None = typer.Option(None, help="Max companies to score"),
    company_id: int | None = typer.Option(None, help="Score a single company"),
    tier: int | None = typer.Option(None, help="Only this tier"),
    rescore: bool = typer.Option(False, help="Re-score companies that already have a score run"),
) -> None:
    """Run the M5 rule chain: match products + personas, score, assign tiers."""
    from sqlalchemy import select as _select

    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.db.models import Company
    from buyerintel.llm.router import LLMRouter
    from buyerintel.score import rules as score_rules

    init_db(get_engine(load_settings().db_url))
    session = get_session(load_settings().db_url)
    install_audit(type(session))
    try:
        session.commit()
        ctx = score_rules.load_context(llm=LLMRouter(session))
        if company_id is not None:
            companies = [session.scalar(_select(Company).where(Company.id == company_id))]
            if companies[0] is None:
                typer.echo(f"no company {company_id}")
                raise typer.Exit(1)
        else:
            from buyerintel.score.scoring import pending_companies

            companies = pending_companies(
                session, limit=limit, tiers=[tier] if tier is not None else None
            )
            if rescore:
                query = _select(Company)
                if tier is not None:
                    query = query.where(Company.tier == tier)
                companies = (
                    list(session.scalars(query).all())[:limit]
                    if limit
                    else list(session.scalars(query).all())
                )
        counts: dict[str, int] = {}
        for company in companies:
            result = score_rules.run_rule_chain(session, company, ctx)
            state_key = result.state or result.reason or "?"
            counts[state_key] = counts.get(state_key, 0) + 1
        session.commit()
        typer.echo(f"scored {len(companies)} companies")
        for state, count in sorted(counts.items()):
            typer.echo(f"  {state}: {count}")
        for company in companies[:20]:
            typer.echo(
                f"  #{company.id} {company.canonical_name}: "
                f"tier={company.tier} score={company.score} state={company.state}"
                f"({company.state_reason})"
            )
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("score-show")
def score_show(company_id: int = typer.Argument(..., help="Company id")) -> None:
    """Print the latest score breakdown for a company (reproducible)."""
    from sqlalchemy import select as _select

    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.db.models import Company, ScoreRun

    init_db(get_engine(load_settings().db_url))
    session = get_session(load_settings().db_url)
    try:
        company = session.scalar(_select(Company).where(Company.id == company_id))
        if company is None:
            typer.echo(f"no company {company_id}")
            raise typer.Exit(1)
        run = session.scalar(
            _select(ScoreRun).where(ScoreRun.company_id == company_id).order_by(ScoreRun.id.desc())
        )
        if run is None:
            typer.echo(f"company {company_id} has no score run")
            raise typer.Exit(1)
        components = (run.components or {}).get("components", {})
        typer.echo(
            f"{company.canonical_name}: total={run.total} tier={run.tier} "
            f"weights=v{run.weights_version} state={company.state}({company.state_reason})"
        )
        for name, points in components.items():
            typer.echo(f"  {name}: {points}")
        detail = (run.components or {}).get("detail", {})
        for name, info in detail.items():
            typer.echo(f"  [{name}] {info}")
    finally:
        session.close()


@app.command("score-tune")
def score_tune() -> None:
    """Auto-tune weights (no-op until 200 outcome-labelled leads exist)."""
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.score import autotune

    init_db(get_engine(load_settings().db_url))
    session = get_session(load_settings().db_url)
    install_audit(type(session))
    try:
        report = autotune.tune(session)
        session.commit()
        typer.echo(str(report))
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("people-list")
def people_list(
    company_id: int | None = typer.Option(None, help="Only this company"),
    decision_makers_only: bool = typer.Option(
        False, "--decision-makers", help="Only decision-makers"
    ),
) -> None:
    """List people with seniority, decision-maker flag and contacts (M6)."""
    from sqlalchemy import select as _select

    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.db.models import Company, ContactPoint, Person

    init_db(get_engine(load_settings().db_url))
    session = get_session(load_settings().db_url)
    try:
        query = _select(Person).order_by(Person.company_id, Person.id)
        if company_id is not None:
            query = query.where(Person.company_id == company_id)
        if decision_makers_only:
            query = query.where(Person.is_decision_maker.is_(True))
        people = session.scalars(query).all()
        if not people:
            typer.echo("no people found")
            return
        companies = {c.id: c.canonical_name for c in session.scalars(_select(Company)).all()}
        for person in people:
            contacts = session.scalars(
                _select(ContactPoint).where(
                    ContactPoint.owner_type == "person", ContactPoint.owner_id == person.id
                )
            ).all()
            contact_text = "; ".join(f"{c.kind}:{c.value}" for c in contacts) or "-"
            typer.echo(
                f"#{person.id} {companies.get(person.company_id, '?')} | "
                f"{person.full_name} | {person.title or '-'} | {person.seniority or '-'} | "
                f"dm={'yes' if person.is_decision_maker else 'no'} | {contact_text}"
            )
    finally:
        session.close()


@app.command("paid-gate-status")
def paid_gate_status() -> None:
    """Show S7 paid-tool gate config, credits used this month, eligible companies."""
    from sqlalchemy import select as _select

    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.db.models import Company
    from buyerintel.enrich.paid import PaidToolGate, credits_used_this_month

    init_db(get_engine(load_settings().db_url))
    session = get_session(load_settings().db_url)
    try:
        gate = PaidToolGate(session)
        used = credits_used_this_month(session)
        budget = float(gate.gate_cfg.get("monthly_credit_budget", 10.0))
        typer.echo(
            f"enabled={gate.gate_cfg.get('enabled', False)} "
            f"min_score={gate.gate_cfg.get('min_score')} "
            f"credits={used}/{budget} budget_left={gate.budget_left():g}"
        )
        for company in session.scalars(_select(Company)).all():
            eligible, reason = gate.eligibility(company)
            if eligible:
                typer.echo(
                    f"  ELIGIBLE #{company.id} {company.canonical_name} (score={company.score})"
                )
    finally:
        session.close()


def _open_session():
    from buyerintel.config import load_settings
    from buyerintel.db.audit import install_audit
    from buyerintel.db.engine import get_engine, get_session, init_db

    init_db(get_engine(load_settings().db_url))
    session = get_session(load_settings().db_url)
    install_audit(type(session))
    return session


@app.command("shipments-import")
def shipments_import(
    file: str = typer.Argument(..., help="Path to the bill-of-lading CSV"),
    source: str = typer.Option("csv", help="Source label stored on the rows"),
) -> None:
    """Import a shipments CSV (generic column mapping, config/shipments.yaml)."""
    from buyerintel.shipments.csv_import import import_shipments_csv

    session = _open_session()
    try:
        stats = import_shipments_csv(session, file, source=source)
        session.commit()
        typer.echo(stats.summary())
        for skip in stats.skipped[:10]:
            typer.echo(f"  skipped: {skip}")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("shipments-fetch")
def shipments_fetch(
    tier: int | None = typer.Option(1, help="Fetch for this tier (S6 is Tier 1)"),
    limit: int | None = typer.Option(None, help="Max companies this run"),
) -> None:
    """Fetch shipments for companies via the enabled ShipmentSources (M7)."""
    from sqlalchemy import select as _select

    from buyerintel.db.models import Company
    from buyerintel.shipments.us_bol import ImportYetiPublicSource

    session = _open_session()
    try:
        query = _select(Company).where(Company.tier == tier).order_by(Company.id)
        companies = session.scalars(query).all()
        if limit is not None:
            companies = companies[:limit]
        source = ImportYetiPublicSource(session)
        if not source.enabled():
            typer.echo("us_bol source is disabled in config/shipments.yaml")
            return
        for company in companies:
            result = source.run_for_company(company)
            typer.echo(f"#{company.id} {company.canonical_name}: {result}")
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("forecast")
def forecast(
    company_id: int | None = typer.Option(None, help="Only this company"),
) -> None:
    """Compute/refresh order forecasts from shipments; print the windows."""
    from buyerintel.forecast import forecast_all

    session = _open_session()
    try:
        rows = forecast_all(session, company_id=company_id)
        session.commit()
        if not rows:
            typer.echo("no forecasts (needs >= 2 dated shipments per company)")
            return
        for f in rows:
            typer.echo(
                f"#{f.company_id} {f.product_key} | n={f.n_shipments} "
                f"conf={f.confidence} | last={f.last_shipment:%Y-%m-%d} "
                f"median={f.median_interval_days}d | "
                f"window={f.window_start:%Y-%m-%d}..{f.window_end:%Y-%m-%d} | "
                f"qty={f.qty_min}-{f.qty_max} | "
                f"value=${f.value_min_usd}-{f.value_max_usd} "
                f"(uv={f.unit_value_usd} from {f.uv_source})"
            )
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@app.command("outreach-log")
def outreach_log(
    company_id: int = typer.Option(..., help="Company id"),
    channel: str = typer.Option(..., help="email|phone|whatsapp|linkedin|..."),
    direction: str = typer.Option("out", help="out|in"),
    outcome: str | None = typer.Option(None, help="sent|opened|replied|bounced|no_reply|..."),
    subject: str | None = typer.Option(None),
    notes: str | None = typer.Option(None),
) -> None:
    """Log one contact event (the system logs and recommends; it never sends)."""
    from buyerintel.crm.outreach import log_outreach

    session = _open_session()
    try:
        event = log_outreach(
            session,
            company_id=company_id,
            channel=channel,
            direction=direction,
            outcome=outcome,
            subject=subject,
            notes=notes,
        )
        session.commit()
        typer.echo(f"logged #{event.id} {direction} {channel} for company {company_id}")
    finally:
        session.close()


@app.command("outreach-next")
def outreach_next(
    tier: int | None = typer.Option(None, help="Only this tier"),
    limit: int | None = typer.Option(20),
) -> None:
    """Next-action engine: one suggested action per company."""
    from buyerintel.crm.outreach import next_actions

    session = _open_session()
    try:
        rows = next_actions(session, tiers=[tier] if tier else None, limit=limit)
        for row in rows:
            channel = f" via {row['channel']}" if row.get("channel") else ""
            typer.echo(
                f"#{row['company_id']} {row['name']}: {row['action']}{channel} ({row['reason']})"
            )
    finally:
        session.close()


@app.command("outreach-list")
def outreach_list(
    never_contacted: bool = typer.Option(
        False, "--never-contacted", help="Companies never contacted"
    ),
    company_id: int | None = typer.Option(None, help="History for one company"),
) -> None:
    """Outreach filters: --never-contacted, or one company's history."""
    from buyerintel.crm.outreach import last_outreach
    from buyerintel.crm.outreach import never_contacted as never

    session = _open_session()
    try:
        if never_contacted:
            companies = never(session)
            typer.echo(f"never contacted: {len(companies)}")
            for company in companies:
                typer.echo(f"  #{company.id} {company.canonical_name}")
            return
        if company_id is None:
            typer.echo("give --never-contacted or --company-id")
            return
        event = last_outreach(session, company_id)
        if event is None:
            typer.echo(f"#{company_id}: never contacted")
            return
        typer.echo(
            f"#{company_id} last: {event.ts:%Y-%m-%d %H:%M} "
            f"{event.direction} {event.channel} ({event.outcome or '?'})"
        )
    finally:
        session.close()


@app.command("sample-offer")
def sample_offer(
    company_id: int = typer.Option(...),
    status: str = typer.Option("offered", help="offered|shipped|delivered|feedback|closed"),
    product_ids: str = typer.Option("", help="Comma-separated product ids"),
) -> None:
    """Log a sample offer with the FIXED terms text (free sample; buyer pays shipping)."""
    from buyerintel.crm.samples import SAMPLE_TERMS, offer_sample

    session = _open_session()
    try:
        ids = [int(x) for x in product_ids.split(",") if x.strip()]
        sample = offer_sample(session, company_id=company_id, product_ids=ids, status=status)
        session.commit()
        typer.echo(f"sample #{sample.id} {status} for company {company_id}")
        typer.echo(f"terms: {SAMPLE_TERMS}")
    finally:
        session.close()


@app.command("sample-status")
def sample_status(
    sample_id: int = typer.Argument(...),
    status: str = typer.Argument(...),
) -> None:
    """Update a sample's status."""
    from buyerintel.crm.samples import set_status

    session = _open_session()
    try:
        sample = set_status(session, sample_id, status)
        session.commit()
        typer.echo(f"sample #{sample.id}: {sample.status}")
    except (LookupError, ValueError) as exc:
        typer.echo(str(exc))
        raise typer.Exit(1) from exc
    finally:
        session.close()


@app.command("quote-log")
def quote_log(
    company_id: int = typer.Option(...),
    price: float = typer.Option(..., help="Calendula's own price - user's call"),
    currency: str = typer.Option("USD"),
    incoterm: str = typer.Option("FOB"),
    qty: float | None = typer.Option(None),
    hs: str | None = typer.Option(None, help="Show the trade-data benchmark for this HS"),
) -> None:
    """Record a quote (date, currency, amount, incoterm). No stored price list."""
    from buyerintel.crm.quotes import benchmark_unit_value, log_quote

    session = _open_session()
    try:
        quote = log_quote(
            session,
            company_id=company_id,
            price=price,
            currency=currency,
            incoterm=incoterm,
            qty=qty,
        )
        session.commit()
        typer.echo(f"quote #{quote.id} {price} {currency} {incoterm} for company {company_id}")
        if hs:
            bench = benchmark_unit_value(session, hs)
            if bench:
                typer.echo(f"benchmark (reference only): {bench}")
    finally:
        session.close()


@app.command("channel-test")
def channel_test(
    company_id: int = typer.Argument(...),
) -> None:
    """Channel recommender: ranked channels for one company (re-learned from replies)."""
    from sqlalchemy import select as _select

    from buyerintel.crm.channels import recommend
    from buyerintel.db.models import Company

    session = _open_session()
    try:
        company = session.scalar(_select(Company).where(Company.id == company_id))
        if company is None:
            typer.echo(f"company #{company_id} not found")
            raise typer.Exit(1)
        for row in recommend(session, company):
            observed = f"{row['observed']:.2f}" if row["observed"] is not None else "-"
            typer.echo(
                f"{row['channel']}: score={row['score']} "
                f"(prior={row['prior']} observed={observed} src={row['source']})"
            )
    finally:
        session.close()


@app.command("content-draft")
def content_draft(
    subject: str | None = typer.Option(None, help="Product to draft for (blank = all trending)"),
    trend_index: float = typer.Option(80.0),
) -> None:
    """Draft B2B content for trending herbs (nothing is posted automatically)."""
    from buyerintel.crm import content as content_mod

    session = _open_session()
    try:
        if subject:
            item = content_mod.draft_content(session, subject=subject, trend_index=trend_index)
            session.commit()
            typer.echo(f"draft #{item.id}: {item.title}")
        else:
            drafts = content_mod.draft_for_trends(session)
            session.commit()
            for item in drafts:
                typer.echo(f"draft #{item.id}: {item.title}")
            if not drafts:
                typer.echo("no trending products above the threshold")
    finally:
        session.close()


@app.command("content-suggest")
def content_suggest(
    content_id: int = typer.Argument(...),
) -> None:
    """Suggestion engine: send/skip per company with reasons."""
    from sqlalchemy import select as _select

    from buyerintel.crm import content as content_mod
    from buyerintel.db.models import Company, ContentItem

    session = _open_session()
    try:
        item = session.get(ContentItem, content_id)
        if item is None:
            typer.echo(f"content #{content_id} not found")
            raise typer.Exit(1)
        rows = content_mod.suggest_recipients(session, item)
        session.commit()
        names = {c.id: c.canonical_name for c in session.scalars(_select(Company)).all()}
        for row in rows:
            typer.echo(
                f"{row.decision.upper()}: {names.get(row.company_id, row.company_id)} "
                f"- {row.reason}"
            )
    finally:
        session.close()


@app.command("export")
def export(
    out: str | None = typer.Option(None, help="Output .xlsx path (default data/)"),
    include_people: bool = typer.Option(
        False, "--include-people/--no-include-people",
        help="YOUR decision at export time: --include-people also writes the "
             "people detail (full names, roles, direct emails, mobiles) into "
             "the Contacts sheet + the Changelog. Default: the company "
             "profile doc only - no personal information."),
) -> None:
    """Generate the multi-sheet Excel workbook (summary, tiers, personas, contacts...)."""
    from buyerintel.export.workbook import export_workbook
    from buyerintel.timeutil import to_local, utcnow

    session = _open_session()
    try:
        path = out or str(Path("data") / f"buyerintel_{to_local(utcnow()):%Y%m%d_%H%M}.xlsx")
        written = export_workbook(session, path, include_people=include_people)
        typer.echo(f"workbook written: {written}")
        typer.echo("mode: " + ("INCLUDE PEOPLE (the Contacts sheet + the "
                               "Changelog carry the people detail - the file "
                               "holds personal information)"
                               if include_people else
                               "company profile only (no personal information "
                               "in the file; the people detail stays in the "
                               "DB + the UI)"))
    finally:
        session.close()




# ------------------------------------------- proxy administration (M10.2.5)
@app.command("proxy-refresh")
def proxy_refresh() -> None:
    """Run the daily proxy refresh right now (the PROXY_REFRESH job's
    logic synchronously - the scheduler enqueues the same as a daily
    job): the proxy files, the gateways, the public lists, and the Tor
    fallback row (reachability). setup.ps1 step 8 calls this."""
    from buyerintel.pipeline.jobs.access import proxy_refresh_job

    session = _open_session()
    try:
        out = proxy_refresh_job(session, None)   # the handler ignores it
        session.commit()
        for key, value in out.result.items():
            typer.echo(f"{key}: {value}")
    finally:
        session.close()


@app.command("proxy-import")
def proxy_import(
    file: str = typer.Argument(..., help="A proxies.txt file (05_M10 s5)."),
) -> None:
    """Import a proxies.txt file (05_M10 s7.1): parse every line, upsert
    by url_hash - importing the same file twice creates no duplicates.
    Credentials are never echoed."""
    from buyerintel.access.proxies import read_proxy_file, sync_file_proxies
    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    try:
        path = Path(file)
        if not path.is_file():
            typer.echo(f"error: {file} does not exist")
            raise typer.Exit(1)
        entries = read_proxy_file(path)
        stats = sync_file_proxies(session, entries)
        typer.echo(
            f"proxy-import: added={stats['added']} dead={stats['dead']} "
            f"total={stats['total']}")
    finally:
        session.close()


@app.command("proxy-list")
def proxy_list() -> None:
    """List the proxy pool (05_M10 s7.1) - masked displays only, never
    the raw URLs or credentials."""
    from sqlalchemy import select

    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.db.models import Proxy

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    try:
        rows = session.scalars(select(Proxy).order_by(Proxy.id)).all()
        typer.echo(f"proxies: {len(rows)}")
        typer.echo("id\thash\tdisplay\tkind\tcountry\tstatus\tema\tuses")
        for r in rows:
            typer.echo(
                f"{r.id}\t{r.url_hash[:8]}\t{r.display}\t{r.kind}\t"
                f"{r.country or '-'}\t{r.status}\t"
                f"{'' if r.success_ema is None else round(r.success_ema, 3)}\t"
                f"{r.uses or 0}")
    finally:
        session.close()


@app.command("proxy-test")
def proxy_test(
    all: bool = typer.Option(False, "--all", help="Check the whole pool."),
    id: int | None = typer.Option(None, "--id", help="Check one proxy id."),
) -> None:
    """Run proxy health checks on demand (05_M10 s7.2): --id N checks one
    proxy, otherwise (or with --all) the whole pool is swept."""
    from buyerintel.access import proxy_health
    from buyerintel.access.config import load_access_config
    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.db.models import Proxy

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    health = load_access_config().proxies.health
    try:
        if id is not None:
            row = session.get(Proxy, id)
            if row is None:
                typer.echo(f"error: proxy {id} does not exist")
                raise typer.Exit(1)
            result = proxy_health.check_proxy(
                session, row, check_url=health.check_url,
                timeout_s=float(health.timeout_s), tls_check=health.tls_check)
            typer.echo(f"proxy {id}: {result.outcome} "
                       f"(status={result.status_code} "
                       f"latency_ms={result.latency_ms})")
            return
        stats = proxy_health.check_all(
            session, check_url=health.check_url,
            timeout_s=float(health.timeout_s), tls_check=health.tls_check)
        typer.echo("proxy-test: "
                   + " ".join(f"{k}={v}" for k, v in stats.items()))
    finally:
        session.close()


@app.command("proxy-remove")
def proxy_remove(
    id: int = typer.Argument(..., help="The proxy id to delete."),
) -> None:
    """Delete a proxy row and its per-host state (05_M10 s13.1). A
    file-sourced proxy returns on the next import while the file still
    lists it - that is the file being the source of truth, not an error."""
    from sqlalchemy import delete

    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.db.models import Proxy, ProxyHostState

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    try:
        row = session.get(Proxy, id)
        if row is None:
            typer.echo(f"error: proxy {id} does not exist")
            raise typer.Exit(1)
        session.execute(delete(ProxyHostState).where(
            ProxyHostState.proxy_id == id))
        session.delete(row)
        session.commit()
        typer.echo(f"proxy {id} removed ({row.display})")
    finally:
        session.close()


# ------------------------------------------------- FlareSolverr (M10.5.4)
@app.command("flaresolverr-check")
def flaresolverr_check() -> None:
    """Health check with the version and user agent FlareSolverr
    reports (05_M10 s13.1); exit 1 with the reason when it is down."""
    from buyerintel.access.flaresolverr import (
        FlareSolverrError,
        get_adapter,
    )

    try:
        data = get_adapter().health()
    except FlareSolverrError as exc:
        typer.echo(f"flaresolverr down: {exc}")
        raise typer.Exit(1) from exc
    typer.echo(f"flaresolverr ready - version={data.get('version')} "
               f"userAgent={data.get('userAgent')}")


# ------------------------------------------- FlareSolverr lifecycle (A.3)

@app.command("flaresolverr-install")
def flaresolverr_install() -> None:
    """Download the latest release, extract to tools/flaresolverr/ and
    record the version (05_M10 s17.4, task M10.A.3)."""
    from buyerintel.access.flaresolverr_admin import install

    try:
        out = install()
    except Exception as exc:    # noqa: BLE001 - honest failure
        typer.echo(f"install failed: {exc}")
        raise typer.Exit(1) from exc
    typer.echo(f"flaresolverr installed: tag {out['tag']} -> "
               f"{out['dest']} ({out['bytes']} bytes)")


@app.command("flaresolverr-start")
def flaresolverr_start() -> None:
    """Start the installed executable and poll the health JSON until
    ready; records the version it reports (task M10.A.3)."""
    from buyerintel.access.flaresolverr_admin import start_process

    try:
        out = start_process()
    except Exception as exc:    # noqa: BLE001 - honest failure
        typer.echo(f"start failed: {exc}")
        raise typer.Exit(1) from exc
    typer.echo(f"flaresolverr started on {out['url']} - "
               f"version={out['version']}")


@app.command("flaresolverr-update")
def flaresolverr_update() -> None:
    """Replace the files when the newest release tag (from the
    releases/latest redirect - no API token) is newer than the
    recorded one (task M10.A.3)."""
    from buyerintel.access.flaresolverr_admin import maybe_update

    try:
        out = maybe_update()
    except Exception as exc:    # noqa: BLE001 - honest failure
        typer.echo(f"update failed: {exc}")
        raise typer.Exit(1) from exc
    if out["action"] == "updated":
        typer.echo(f"flaresolverr updated: {out['from']} -> {out['to']}")
    else:
        typer.echo(f"flaresolverr already current "
                   f"({out.get('version') or 'not installed'})"
                   + (f" - {out['detail']}" if out.get("detail") else ""))


# ---------------------------------------------------- Webshare sync (A.4)

@app.command("proxy-sync-webshare")
def proxy_sync_webshare_cmd() -> None:
    """With webshare_api_key: page through Webshare's proxy list
    (mode direct), write the valid proxies to
    data/proxies.webshare.txt (kind=datacenter source=webshare, the
    bandwidth budget tag) and sync the proxy table (05_M10 s17.4,
    task M10.A.4). Credentials never in the output (A3)."""
    from buyerintel.access.webshare import sync_webshare
    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    try:
        out = sync_webshare(session)
        if out.get("skipped"):
            typer.echo(f"skipped: {out['skipped']} - run buyerintel "
                       "setup-keys")
            return
        typer.echo(f"webshare synced: {out['fetched']} results, "
                   f"{out['written']} valid written to "
                   f"data/proxies.webshare.txt, "
                   f"{out['sync']['added']} added to the proxy table")
    except Exception as exc:    # noqa: BLE001 - honest failure
        typer.echo(f"webshare sync failed: {exc}")
        raise typer.Exit(1) from exc
    finally:
        session.close()


# --------------------------------------------- the selftest family (9.1)

@app.command("access-selftest")
def access_selftest_cmd(
    rung: int = typer.Option(
        None, "--rung", help="Test only THIS rung (1-6)."),
    engines: bool = typer.Option(
        False, "--engines", help="Include the engine rows."),
    challenges: bool = typer.Option(
        False, "--challenges", help="Include the challenge-kind rows."),
) -> None:
    """The self-test table: component | state | detail (05_M10 s13.1,
    task M10.9.1). The rung probes touch the live web - the real
    command's job, never a test's."""
    from buyerintel.access.selftest import selftest_rows
    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    try:
        rows = selftest_rows(session, rung=rung, engines=engines,
                             challenges=challenges)
    finally:
        session.close()
    for r in rows:
        typer.echo(f"{r['state']:<17} {r['component']:<22} "
                   f"{r['detail']}")
    fails = [r for r in rows if r["state"] == "fail"]
    if fails:
        raise typer.Exit(1)


@app.command("captcha-quota")
def captcha_quota_cmd() -> None:
    """Solves used and left today and this month per provider (the
    ledger's windows; 05_M10 s13.1, task M10.9.1)."""
    from buyerintel.access.selftest import quota_rows
    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    try:
        rows = quota_rows(session)
    finally:
        session.close()
    typer.echo(f"{'provider':<12} {'used today':>10} {'left today':>10} "
               f"{'used month':>10} {'left month':>10}  demoted")
    for r in rows:
        left_today = r["left_today"] if r["left_today"] is not None else "-"
        left_month = r["left_month"] if r["left_month"] is not None else "-"
        typer.echo(f"{r['provider']:<12} {r['used_today']:>10} "
                   f"{str(left_today):>10} {r['used_month']:>10} "
                   f"{str(left_month):>10}  {str(r['demoted']).lower()}")


@app.command("captcha-test")
def captcha_test_cmd(
    kind: str = typer.Option(
        ..., "--kind", help="recaptcha_v2 | recaptcha_v3 | hcaptcha | "
        "cloudflare_turnstile."),
    url: str = typer.Option(
        None, "--url", help="A LIVE demo page URL carrying the widget "
        "(the vendors host no demo pages - see the capture log)."),
) -> None:
    """LIVE solver smoke test - a real challenge of the given kind
    solved through the chain (05_M10 s13.1; a live command, never run
    by tests - line 422)."""
    from buyerintel.access.selftest import run_captcha_test

    try:
        rows = run_captcha_test(kind=kind, url=url)
    except Exception as exc:    # noqa: BLE001 - honest failure
        typer.echo(f"captcha-test failed: {exc}")
        raise typer.Exit(1) from exc
    for r in rows:
        typer.echo(f"{r['state']:<8} {r['provider']:<12} {r['detail']}")


@app.command("engines-verify")
def engines_verify_cmd(
    all: bool = typer.Option(
        False, "--all", help="Verify every registered engine."),
    engine: str = typer.Option(
        None, "--engine", help="Verify ONE engine's fixtures."),
) -> None:
    """Re-parse the engines' saved fixtures through their adapters
    (05_M10 s17.6.4, task M10.9.1): only if all pass does the status
    return to ok. Offline by design - the fixtures, never the web."""
    from buyerintel.access.verify import verify_rows

    if not all and not engine:
        typer.echo("pass --all (every engine) or --engine NAME")
        raise typer.Exit(2)
    try:
        rows = verify_rows(engine=engine)
    except ValueError as exc:
        typer.echo(str(exc))
        raise typer.Exit(2) from exc
    for r in rows:
        typer.echo(f"{r['state']:<12} {r['engine']:<14} "
                   f"fixtures={r['fixtures']:<3} verified={r['verified']:<10} "
                   f"{r['detail']}")
    if any(r["state"] == "fail" for r in rows):
        typer.echo("engines-verify: FAIL - repair before the status "
                   "returns to ok (17.6.4)")
        raise typer.Exit(1)


@app.command("access-stats")
def access_stats_cmd(
    days: int = typer.Option(7, "--days", help="How many days back to aggregate."),
) -> None:
    """Per host and rung: attempts, successes, challenges, solves used,
    bytes; plus the deferred jobs (05_M10 S9 + s10.8)."""
    from buyerintel.access.stats import access_stats, deferred_jobs
    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    try:
        rows = access_stats(session, days=days)
        if not rows:
            typer.echo(f"no attempts recorded in the last {days} days")
        else:
            typer.echo(f"{'host':<28} {'rung':>4} {'att':>5} {'ok':>5} "
                       f"{'chall':>5} {'solve':>5} {'bytes':>9}")
            for r in rows:
                typer.echo(f"{(r['host'] or '?'):<28} {r['rung'] or 0:>4} "
                           f"{r['attempts']:>5} {r['successes']:>5} "
                           f"{r['challenges']:>5} {r['solves']:>5} "
                           f"{r['bytes']:>9}")
        d = deferred_jobs(session)
        resume = (d["earliest_resume"].strftime("%Y-%m-%d %H:%M")
                  if d["earliest_resume"] is not None else "-")
        typer.echo(f"deferrals: {d['deferred_now']} deferred now, "
                   f"{d['total_deferrals']} total; earliest resume {resume}")
        for reason in d["reasons"]:
            typer.echo(f"  - {reason}")
    finally:
        session.close()


@app.command("setup-check")
def setup_check_cmd() -> None:
    """Print each prerequisite and its state (05_M10 s17.3, task
    M10.A.1): ok / missing / unknown, with the remedy in the detail.
    Never prints a secret value (A3)."""
    from buyerintel.setup import prerequisites

    rows = prerequisites()
    for r in rows:
        typer.echo(f"{r['state']:<8} {r['name']:<22} {r['detail']}")
    counts = {}
    for r in rows:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    summary = ", ".join(f"{v} {k}" for k, v in sorted(counts.items()))
    typer.echo(f"setup-check: {len(rows)} prerequisites ({summary})")


@app.command("setup-keys")
def setup_keys_cmd() -> None:
    """For each missing key: open its sign-up page, prompt with hidden
    input, test the key with one harmless call, write it to
    config/secrets.yaml and restrict the file to the current user
    (05_M10 s17.2, task M10.A.2). Enter skips a key."""
    from buyerintel.setup_keys import run_setup_keys

    rows = run_setup_keys()
    for r in rows:
        typer.echo(f"{r['state']:<8} {r['provider']:<10} {r['detail']}")
    typer.echo("setup-keys done - config/secrets.yaml updated (Enter "
               "had skipped the rest)")




# ------------------------------------------- capture tools (M10.4.1, 13.1)
@app.command("capture-page")
def capture_page_cmd(
    url: str = typer.Argument(..., help="The page to capture."),
    rung: int = typer.Option(
        None, "--rung",
        help="Capture what THIS rung sees (1-6). Default: the ladder's own "
             "escalation."),
    purpose: str = typer.Option(
        None, "--purpose",
        help="Why this capture (goes in the log row's Surface column)."),
    out: str = typer.Option(
        None, "--out",
        help="Output directory (default: data/captures/<timestamp>)."),
    note: str = typer.Option(
        None, "--note", help="Free-text note for the metadata + the log row."),
    log: str = typer.Option(
        None, "--log",
        help="The capture log file (default docs/M10_CAPTURE_LOG.md; "
             "pass another path to keep tests and experiments out of "
             "the tracked log)."),
) -> None:
    """Fetch through the access layer and save the HTML, the metadata JSON
    and (browser rung) a screenshot; append a line to the capture log."""
    from buyerintel.access.capture import capture_page
    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    try:
        meta = capture_page(session, url, rung=rung, purpose=purpose,
                            out=out, note=note, log_path=log)
    finally:
        session.close()
    typer.echo(f"capture: outcome={meta['outcome']} rung={meta['rung']}")
    for key, path in (meta.get("files") or {}).items():
        if path:
            typer.echo(f"  {key}: {path}")
    if meta["outcome"] == "blocked":
        typer.echo(f"  note: {meta.get('note', '')}")


@app.command("capture-serp")
def capture_serp_cmd(
    engine: str = typer.Option(
        ..., "--engine",
        help="The engine (a repo-documented page URL: bing, yahoo_japan, "
             "naver)."),
    query: str = typer.Option(..., "--query", help="The query text."),
    country: str = typer.Option(
        None, "--country",
        help="Recorded in the metadata + the log row (no URL params are "
             "invented)."),
    page: int = typer.Option(None, "--page", help="Recorded in the metadata + the log row."),
    rung: int = typer.Option(None, "--rung", help="Capture what THIS rung sees (1-6)."),
    out: str = typer.Option(None, "--out", help="Output directory."),
    log: str = typer.Option(
        None, "--log",
        help="The capture log file (default docs/M10_CAPTURE_LOG.md; "
             "pass another path to keep tests and experiments out of "
             "the tracked log)."),
) -> None:
    """Capture an engine's result page through the access layer (13.1)."""
    from buyerintel.access.capture import capture_serp
    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    try:
        meta = capture_serp(session, engine=engine, query=query,
                            country=country, page=page, rung=rung, out=out,
                            log_path=log)
    finally:
        session.close()
    typer.echo(f"capture: outcome={meta['outcome']} rung={meta['rung']} "
               f"engine={meta['engine']}")
    for key, path in (meta.get("files") or {}).items():
        if path:
            typer.echo(f"  {key}: {path}")


@app.command("capture-all")
def capture_all_cmd(
    only: str = typer.Option(
        None, "--only", help="Capture only ONE engine's planned pages."),
    resume: bool = typer.Option(
        False, "--resume", help="Skip the finished captures (the state "
        "file data/capture_state.json)."),
) -> None:
    """The capture campaign (05_M10 s17.3, task M10.A.5): the plan
    (config/capture_plan.yaml, generated on first run), every page
    through the access layer at normal pacing, the fixtures under
    tests/fixtures/, the log lines, and data/capture_report.md."""
    from buyerintel.access.capture_all import run_capture_all
    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    try:
        out = run_capture_all(only=only, resume=resume, session=session)
    finally:
        session.close()
    typer.echo(f"capture-all: {out['captured']} captured, "
               f"{out['deferred']} deferred, {out['blocked']} blocked, "
               f"{out['skipped']} skipped")
    typer.echo(f"report: {out['report']}")


@app.command("maps-plan")
def maps_plan_cmd(
    auto: bool = typer.Option(
        False, "--auto", help="Choose the countries by 17.7's order "
        "(the Tier 1/2 company counts, then the trade_flow value, "
        "then personas.yaml's targets) instead of --country."),
    country: str = typer.Option(
        None, "--country", help="One country (ISO3) to expand."),
    min_pop: int = typer.Option(
        None, "--min-pop", help="The city population floor "
        "(default 100,000)."),
    grid: int = typer.Option(
        None, "--grid", help="Force the grid N (default: 12.3's rule "
        "by population)."),
    keywords: str = typer.Option(
        None, "--keywords", help="Comma-separated keywords (default: "
        "12.3's roles x categories)."),
    nightly: int = typer.Option(
        None, "--nightly", help="Max MAPS_SEARCH jobs to enqueue now "
        "(default maps_auto.nightly_searches, 30)."),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Choose and count, enqueue nothing."),
) -> None:
    """Expand a Maps plan into MAPS_SEARCH jobs (05_M10 12.3 + 17.7,
    task M10.A.9). With --auto the countries are chosen by the tier
    counts, then trade value, then personas targets (top
    maps_auto.countries). Cities come from data/geo/cities_<ISO2>.csv
    (geo-sync, M10.8.1) - a country without the file is reported
    pending, never invented. The MAPS_SEARCH handlers are M10.8.5's;
    until then the enqueued jobs sit honest on the queue (DECISIONS
    M10.9.3)."""
    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.geo.plan import expand_plan, maps_auto_config

    cfg = maps_auto_config()
    nightly_n = nightly if nightly is not None else cfg["nightly_searches"]
    min_pop_n = min_pop if min_pop is not None else cfg["min_pop"]
    kw = ([k.strip() for k in keywords.split(",")] if keywords else None)

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    try:
        if kw is not None:
            import buyerintel.geo.plan as plan_mod
            orig = plan_mod.keywords
            plan_mod.keywords = lambda: kw
            try:
                out = expand_plan(
                    session, countries=[country] if country else None,
                    top_n=cfg["countries"], nightly=nightly_n,
                    refresh_days=cfg["refresh_days"], min_pop=min_pop_n,
                    cell_span_deg=cfg["cell_span_deg"], dry_run=dry_run)
            finally:
                plan_mod.keywords = orig
        else:
            out = expand_plan(
                session, countries=[country] if country else None,
                top_n=cfg["countries"], nightly=nightly_n,
                refresh_days=cfg["refresh_days"], min_pop=min_pop_n,
                cell_span_deg=cfg["cell_span_deg"], dry_run=dry_run)
    finally:
        session.close()
    typer.echo(f"maps-plan: countries={','.join(out['countries']) or '-'}")
    typer.echo(f"  tiles={out['tiles']} recent_skipped={out['recent_skipped']} "
               f"enqueued={out['enqueued']} deduped={out['deduped']}")
    if dry_run:
        typer.echo(f"  (dry run - {out.get('would_enqueue', 0)} would "
                   "enqueue)")
    if out["pending_geo_sync"]:
        typer.echo(f"  pending geo-sync (M10.8.1): "
                   f"{', '.join(out['pending_geo_sync'])}")


@app.command("maintenance")
def maintenance_cmd(
    install_browsers: bool = typer.Option(
        False, "--install-browsers",
        help="Also run the weekly `uv run scrapling install` "
        "(idempotent)."),
) -> None:
    """The maintenance pass (05_M10 task M10.A.12): the data-size
    check (the 5 GB warning with the biggest folders) + the
    updates-available list for the main libraries (read-only, NEVER
    applied) - persisted to data/maintenance_report.json for the UI's
    Maintenance tab."""
    from buyerintel.system.maintenance import maintenance_summary, run_maintenance

    report = run_maintenance(install_browsers=install_browsers)
    typer.echo(f"maintenance: {maintenance_summary(report)}")
    for line in report["update_lines"]:
        typer.echo(f"  {line}")
    for f in report["size"]["biggest"][:5]:
        typer.echo(f"  biggest: {f['path']} ({f['human']})")
    if report.get("scrapling_install"):
        typer.echo(f"scrapling install: {report['scrapling_install']}")


@app.command("setup-report")
def setup_report_cmd() -> None:
    """Write docs/SETUP_REPORT.md (05_M10 task M10.A.10): every
    prerequisite with its version, state (done / skipped / failed),
    the reason and the next step - plus the next missions from
    M10_PROGRESS.md's Current block. Local checks only (no web)."""
    from buyerintel.system.setup_report import generate

    result = generate()
    counts = result["counts"]
    typer.echo(f"setup-report: {counts['done']} done / "
               f"{counts['skipped']} skipped / {counts['failed']} failed")
    typer.echo(f"report: {result['path']}")
    for item in result["items"]:
        if item["state"] != "done":
            typer.echo(f"  {item['state'].upper():7} {item['name']}: "
                       f"{item['reason'] or '-'}"
                       + (f"  -> {item['next']}" if item["next"] else ""))


if __name__ == "__main__":
    app()
