"""Door A: SOURCE_PROBE and MINE_SOURCE (04_M9 s7.3, s7.7; task M9.3.5).

probe_source: fetch (FetchLadder), classify the kind, find the list page
(follow up to 3 candidates when the start page is not a list), run the
scenario ladder in dry-run mode (max_pages from `sources.yaml`), write a
`scrape_run` and decide the source's status (active/dormant/failing).

mine_source: the same fetch and ladder for real, rows into
`intake_rows(door='A')`, a `scrape_run`, and the source bookkeeping.

Error classes (s7.7, first match wins): network, timeout, blocked,
needs_js, no_list, parse_empty, unknown. The fetch-level classes are
decided BEFORE the ladder runs (a 403/challenge is `blocked`; a 200
JavaScript shell is `needs_js` when the browser rung is unavailable or
also failed) - that is the table's first-match order applied to the
steps in the order they happen.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from buyerintel.access.types import Deferred
from buyerintel.db.models import ScrapeRun, Source
from buyerintel.enrich.fetch import BlockedError, FetchLadder
from buyerintel.intake.core import intake_rows
from buyerintel.sources.config import load_sources_config
from buyerintel.sources.scenarios import (
    LadderReport,
    PageContext,
    ScenarioResult,
    is_js_shell,
    run_ladder,
)
from buyerintel.timeutil import utcnow

log = logging.getLogger(__name__)

_LIST_CANDIDATES = 3  # s7.3 step 3: follow up to 3 candidate list pages
PROBE_OK_DAYS = 7     # s7.3 step 5: active -> next_check_at = now + 7 days
PROBE_FAIL_DAYS = 30  # s7.3 step 5: dormant -> next_check_at = now + 30 days


@dataclass
class ProbeReport:
    """What one probe returns (s7.3)."""

    ok: bool
    status: str                      # active|dormant|failing
    error_class: str | None = None
    rows_found: int = 0
    list_page: str | None = None
    strategy: str | None = None
    rung: int | None = None
    notes: list[str] = field(default_factory=list)
    mine: bool = False               # a list was found: enqueue MINE_SOURCE


def _ladder_fetch(session: Session, ladder_config: dict | None):
    """The PageContext.fetch callable: every sub-page load goes through
    the FetchLadder (s7.8: never a second fetcher)."""
    ladder = FetchLadder(session, config=ladder_config)

    def fetch(url: str) -> str:
        try:
            return ladder.fetch(url).html
        except Deferred:
            raise   # 'not now' - the job handler defers (10.1, M10.5.5)
        except BlockedError as exc:
            raise RuntimeError(f"blocked: {exc}") from exc

    return fetch


def _load_page(
    session: Session, url: str, *, ladder_config: dict | None, render
) -> tuple[str | None, int | None, str | None, list[str]]:
    """Fetch one page through the ladder and decide the fetch-level error
    class (s7.7). Returns (html, rung, error_class, notes)."""
    ladder = FetchLadder(session, config=ladder_config)
    try:
        result = ladder.fetch(url)
    except Deferred:
        raise   # 'not now' - the job handler defers (10.1, M10.5.5)
    except BlockedError as exc:
        return None, exc.rung, "blocked", [f"blocked: {exc}"]
    except Exception as exc:  # noqa: BLE001 - DNS/TLS/anything else
        return None, None, "network", [f"{type(exc).__name__}: {exc}"]
    html = result.html or ""
    if not is_js_shell(html):
        return html, result.rung, None, []
    # s7.7: a 200 JavaScript shell - escalate to the browser rung ourselves
    # (the ladder's min_visible_chars escalation cannot hand back the shell
    # for classification, and the probe needs the class, not just the block)
    if render is None:
        return None, result.rung, "needs_js", [
            "JavaScript shell (visible text under 500 chars); "
            "browser unavailable; run: uv run scrapling install"]
    try:
        out = render(url)
    except Exception as exc:  # noqa: BLE001 - any browser failure: needs_js
        return None, result.rung, "needs_js", [
            f"JavaScript shell; browser render failed: {exc}"]
    notes = [f"rendered by the browser rung (shell at rung {result.rung})"]
    if out.json_payloads:
        notes.append(f"{len(out.json_payloads)} JSON payload(s) captured")
    return out.html, result.rung, None, notes


def _classify_kind(url: str, html: str, cfg) -> str | None:
    """s7.3 step 2: page kind from the classify keywords (url + visible
    text); stored only when the current kind is other/unset."""
    hay = f"{url} {(html or '').lower()}"
    best, hits = None, 0
    for kind, words in (cfg.classify.model_dump() or {}).items():
        n = sum(hay.count(str(w).lower()) for w in words)
        if n > hits:
            best, hits = kind, n
    return best


def _intake_label(source: Source) -> str:
    """The intake `source` label for Door A rows."""
    return source.name or source.host or source.url


def _update_source_status(source: Source, *, ok: bool, cfg) -> None:
    """s7.3 step 5: active (+7d) or dormant (+30d); 3 failed probes ->
    failing."""
    if ok:
        source.status = "active"
        source.fail_count = 0
        source.next_check_at = utcnow() + timedelta(days=PROBE_OK_DAYS)
    else:
        source.fail_count = (source.fail_count or 0) + 1
        source.status = "failing" if source.fail_count >= 3 else "dormant"
        source.next_check_at = utcnow() + timedelta(days=PROBE_FAIL_DAYS)


def _write_run(
    session: Session, source: Source, *, url: str, started, ok: bool,
    strategy: str | None, rung: int | None, pages: int, rows_found: int,
    rows_new: int, attempts: list[dict], sample: list, error_class: str | None,
    notes: list[str],
) -> ScrapeRun:
    run = ScrapeRun(
        source_id=source.id, url=url, started_at=started, finished_at=utcnow(),
        ok=ok, strategy=strategy, rung=rung, pages=pages,
        rows_found=rows_found, rows_new=rows_new, attempts=attempts,
        sample=sample, error_class=error_class,
        notes="; ".join(notes)[:2000] or None)
    session.add(run)
    session.flush()
    return run


def _run_dry(
    session: Session, url: str, html: str, *, render, cfg, ladder_config,
    recipe: dict | None = None,
) -> tuple[LadderReport, PageContext]:
    """The scenario ladder in dry-run mode (s7.3 step 4: no intake)."""
    ctx = PageContext(
        url=url, html=html, fetch=_ladder_fetch(session, ladder_config),
        render=render, recipe=recipe)
    report = run_ladder(
        ctx, min_rows=cfg.min_rows, max_pages=cfg.max_pages_probe,
        max_scroll_rounds=cfg.max_scroll_rounds, recipe=recipe)
    return report, ctx


def probe_source(
    session: Session,
    source: Source,
    *,
    render=None,
    ladder_config: dict | None = None,
    sites_dir=None,
) -> ProbeReport:
    """SOURCE_PROBE (s7.3): fetch, classify, find the list page, dry-run
    the ladder, write the scrape_run and decide the status. Returns the
    report; `report.mine` tells the caller to enqueue MINE_SOURCE."""
    from buyerintel.sources.recipes import load_recipe

    cfg = load_sources_config()
    started = utcnow()
    notes: list[str] = []
    recipe, recipe_path = load_recipe(source, sites_dir=sites_dir)
    if recipe is not None:
        notes.append(f"recipe: {recipe_path.name}")

    html, rung, error_class, fetch_notes = _load_page(
        session, source.url, ladder_config=ladder_config, render=render)
    notes.extend(fetch_notes)
    source.last_probed_at = utcnow()

    if html is not None:
        # s7.3 step 2: store the classified kind only when other/unset
        if source.kind in (None, "other"):
            classified = _classify_kind(source.url, html, cfg)
            if classified:
                source.kind = classified

        report, _ctx = _run_dry(session, source.url, html, render=render,
                                cfg=cfg, ladder_config=ladder_config,
                                recipe=recipe)
        list_page, strategy = source.url, report.winner

        # s7.3 step 3: the start page is not a list - follow up to 3
        # candidate list pages, keep the best (most rows)
        if report.winner is None and report.error_class in (None, "no_list"):
            from buyerintel.exhibitors.auto import find_list_pages

            for candidate in find_list_pages(html, source.url)[:_LIST_CANDIDATES]:
                cand_url = candidate["url"]
                cand_html, _r, _c, _n = _load_page(
                    session, cand_url, ladder_config=ladder_config,
                    render=render)
                if cand_html is None:
                    continue
                cand_report, _ctx2 = _run_dry(
                    session, cand_url, cand_html, render=render, cfg=cfg,
                    ladder_config=ladder_config, recipe=recipe)
                report.attempts.extend(cand_report.attempts)
                if len(cand_report.result.rows) > len(report.result.rows):
                    report = cand_report
                    list_page = cand_url
        rows_found = len(report.result.rows)
        if report.winner is None:
            error_class = report.error_class or error_class or "parse_empty"
            notes.extend(report.result.notes)
        ok = report.winner is not None
        strategy = report.winner
        sample = [
            {"name": r.name, "website": r.website, "country": r.country,
             "city": r.city, "profile_url": r.profile_url}
            for r in report.result.rows[:5]]
        pages = report.result.pages
        attempts = report.attempts
    else:
        # fetch-level failure: the ladder never ran
        ok = False
        rows_found = 0
        list_page, strategy = source.url, None
        sample, pages, attempts = [], 0, []

    _update_source_status(source, ok=ok, cfg=cfg)
    _write_run(
        session, source, url=list_page, started=started, ok=ok,
        strategy=strategy, rung=rung, pages=pages, rows_found=rows_found,
        rows_new=0, attempts=attempts, sample=sample,
        error_class=None if ok else (error_class or "unknown"), notes=notes)
    return ProbeReport(
        ok=ok, status=source.status, error_class=error_class,
        rows_found=rows_found, list_page=list_page, strategy=strategy,
        rung=rung, notes=notes, mine=ok)


def mine_source(
    session: Session,
    source: Source,
    *,
    expo_id: int | None = None,
    year: int | None = None,
    render=None,
    ladder_config: dict | None = None,
    sites_dir=None,
) -> dict:
    """MINE_SOURCE (s6.2): the scenario ladder for real, rows into
    intake (`door='A'`), a scrape_run, and the source bookkeeping.
    `expo_id` (+ optional year) links an edition and creates appearances.

    s7.5 learning: a successful ladder on a source WITHOUT a recipe writes
    `config/sites/_learned/<host>.yaml` (winning scenario + parameters);
    the next mine tries that scenario first; a learned run returning less
    than half of `source.last_rows` deletes the file and falls back to the
    full ladder."""
    from urllib.parse import urlsplit

    from buyerintel.sources.recipes import (
        LEARNED_DIR_NAME,
        delete_learned,
        learned_path,
        load_recipe,
        write_learned,
    )

    cfg = load_sources_config()
    started = utcnow()
    notes: list[str] = []
    prev_last_rows = source.last_rows

    recipe, recipe_path = load_recipe(source, sites_dir=sites_dir)
    learned = (recipe_path is not None
               and recipe_path.parent.name == LEARNED_DIR_NAME)
    if recipe is not None:
        notes.append(f"recipe: {recipe_path.name}")

    html, rung, error_class, fetch_notes = _load_page(
        session, source.url, ladder_config=ladder_config, render=render)
    notes.extend(fetch_notes)

    expo = None
    if expo_id is not None:
        from buyerintel.db.models import Expo

        expo = session.get(Expo, expo_id)
        if expo is None:
            raise ValueError(f"MINE_SOURCE: expo {expo_id} does not exist")

    intake_result = None
    if html is None:
        report = LadderReport(winner=None,
                              result=ScenarioResult(ok=False, rows=[]),
                              attempts=[], error_class=error_class)
    else:
        ctx = PageContext(
            url=source.url, html=html,
            fetch=_ladder_fetch(session, ladder_config), render=render,
            recipe=recipe)
        report = run_ladder(
            ctx, min_rows=cfg.min_rows, max_pages=cfg.max_pages_mine,
            max_scroll_rounds=cfg.max_scroll_rounds, recipe=recipe)
        # s7.5 relearn: the learned scenario returned less than half of the
        # last successful mine - delete the file, run the full ladder
        if (learned and prev_last_rows
                and (report.winner is None
                     or len(report.result.rows) < prev_last_rows / 2)):
            host = urlsplit(source.url or "").hostname or ""
            delete_learned(host, sites_dir=sites_dir)
            recipe = None
            notes.append(
                f"learned recipe dropped (under half of {prev_last_rows} "
                "rows) - full ladder")
            report = run_ladder(
                ctx, min_rows=cfg.min_rows, max_pages=cfg.max_pages_mine,
                max_scroll_rounds=cfg.max_scroll_rounds, recipe=None)
        if report.winner is not None:
            rows_found = len(report.result.rows)
            intake_result = intake_rows(
                session, report.result.rows, source=_intake_label(source),
                door="A", expo=(expo.name, year) if expo else None)
            if expo is not None:
                # s7.6 item 4: the mine writes the edition's counts and the
                # expo's mine bookkeeping
                from buyerintel.db.models import ExpoEdition

                edition = session.scalar(
                    select(ExpoEdition).where(
                        ExpoEdition.expo_id == expo.id,
                        ExpoEdition.year == year)
                ) if year is not None else None
                if edition is None and year is not None:
                    edition = ExpoEdition(expo_id=expo.id, year=year)
                    session.add(edition)
                if edition is not None:
                    edition.exhibitor_count = rows_found
                    edition.mined_at = utcnow()
                expo.last_mined_at = utcnow()
                expo.rows_last = rows_found
            # s7.5 learning: a success on a source without a (hand) recipe
            if getattr(source, "recipe", None) is None \
                    and not learned_path(
                        urlsplit(source.url or "").hostname or "",
                        sites_dir=sites_dir).exists():
                write_learned(
                    urlsplit(source.url or "").hostname or "",
                    report.winner, scroll_rounds=cfg.max_scroll_rounds,
                    sites_dir=sites_dir)
                notes.append(f"learned recipe written: {report.winner}")
        else:
            error_class = report.error_class or error_class or "parse_empty"
            notes.extend(report.result.notes)

    rows_found = len(report.result.rows)  # also set in the winner branch
    rows_new = 0
    if intake_result is not None:
        rows_new = len(intake_result.created) + len(intake_result.merged)
        notes.append(
            f"intake: created={len(intake_result.created)} "
            f"merged={len(intake_result.merged)} "
            f"skipped={intake_result.skipped} errors={len(intake_result.errors)}")

    source.last_mined_at = utcnow()
    source.last_rows = rows_found
    source.total_rows = (source.total_rows or 0) + rows_new
    _update_source_status(source, ok=report.winner is not None, cfg=cfg)

    sample = [
        {"name": r.name, "website": r.website, "country": r.country,
         "city": r.city, "profile_url": r.profile_url}
        for r in report.result.rows[:5]]
    _write_run(
        session, source, url=source.url, started=started,
        ok=report.winner is not None, strategy=report.winner, rung=rung,
        pages=report.result.pages, rows_found=rows_found, rows_new=rows_new,
        attempts=report.attempts, sample=sample,
        error_class=None if report.winner else (error_class or "unknown"),
        notes=notes)
    return {
        "ok": report.winner is not None,
        "strategy": report.winner,
        "rows_found": rows_found,
        "rows_new": rows_new,
        "error_class": None if report.winner else (error_class or "unknown"),
        "companies_created": len(intake_result.created) if intake_result else 0,
        "companies_merged": len(intake_result.merged) if intake_result else 0,
    }
