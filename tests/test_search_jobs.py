"""Door B jobs: SEARCH_RUN + SOURCE_SEED, and the expo name-to-site search
(04_M9 s7.2 methods 1/2/4 + s8.5, task M9.5.7 - tests BEFORE implementation).

The classifier (s8.5) hands every result its routing (ResultClass: intake
row, source_kind, profile_name, drop); THESE jobs do the routing:
- company_site / marketplace_listing -> IntakeRow -> intake_rows(door='B')
- expo_page / association_page / directory_listing -> upsert_source(
  discovered_via='search') -> a SOURCE_PROBE job
- junk / article_news / unmatched social -> dropped (still counted in
  search_run.classified).

THE ACCEPTANCE: with fake engines, a run returning one company site, one
directory and one expo page creates one company and two probe jobs.
"""

from __future__ import annotations

import json

from sqlalchemy import select

import buyerintel.search.router as router_mod
from buyerintel.db.models import (
    Company,
    ContactPoint,
    Expo,
    SearchRun,
    Source,
    WorkItem,
)
from buyerintel.pipeline.registry import REGISTRY
from buyerintel.pipeline.worker import _execute
from buyerintel.search.adapters.base import SearchResult
from buyerintel.search.router import RouterStats

# --------------------------------------------------------------- fakes


def _rows():
    """Five scripted results: one company site, one directory, one expo
    page, two junk (the s9 acceptance list)."""
    return [
        SearchResult(
            engine="duckduckgo", title="Kräuter Müller GmbH", url="https://kraeuter-mueller.de/"
        ),
        SearchResult(
            engine="duckduckgo",
            title="European food suppliers directory",
            url="https://www.fooddirectory.eu/suppliers",
        ),
        SearchResult(
            engine="duckduckgo",
            title="Biofach exhibitors",
            url="https://www.biofach.de/en/exhibitors",
        ),
        SearchResult(
            engine="duckduckgo", title="search results", url="https://www.google.com/search?q=herbs"
        ),
        SearchResult(
            engine="duckduckgo",
            title="translate page",
            url="https://translate.google.com/?sl=de&tl=en",
        ),
    ]


def _fake_engine(monkeypatch):
    def fake(query: str, *, max_results: int):
        return _rows()

    monkeypatch.setattr(router_mod, "_ddgs_search", fake)


class _FakeRouter:
    """A scripted SearchRouter replacement (no engines at all)."""

    def __init__(self, results, stats=None):
        self._results = results
        self._stats = stats or RouterStats()

    def search(self, query, *, query_type="general", country=None, engines=None, max_results=10):
        return self._results, self._stats


# ------------------------------------------------- the s9 acceptance


def test_search_run_job_creates_one_company_and_two_probe_jobs(session, monkeypatch):
    """THE ACCEPTANCE: a run returning one company site, one directory and
    one expo page creates one company and two probe jobs (junk dropped,
    search_run.classified counts correct)."""
    _fake_engine(monkeypatch)
    item = WorkItem(job_type="SEARCH_RUN", payload={"query": "herbs exporters germany"})
    session.add(item)
    session.flush()

    assert _execute(session, item) == "done"

    # one new company from the company_site result (name_guess flow)
    companies = session.scalars(select(Company)).all()
    assert len(companies) == 1
    assert companies[0].website_url == "https://kraeuter-mueller.de"

    # two new source rows: the directory and the expo page
    sources = session.scalars(select(Source)).all()
    assert {s.kind for s in sources} == {"directory", "expo"}
    assert all(s.discovered_via == "search" for s in sources)

    # two probe jobs queued for exactly those sources
    probes = session.scalars(select(WorkItem).where(WorkItem.job_type == "SOURCE_PROBE")).all()
    assert {p.entity_id for p in probes} == {s.id for s in sources}
    assert len(probes) == 2

    # junk dropped: no source, no company carries the google urls
    urls = {s.url for s in sources} | {c.website_url for c in companies}
    assert "https://www.google.com/search?q=herbs" not in urls
    assert "https://translate.google.com/?sl=de&tl=en" not in urls

    # the run's classification counts are stored (s8.5)
    run = session.scalar(select(SearchRun))
    assert run.classified == {"company_site": 1, "directory_listing": 1, "expo_page": 1, "junk": 2}
    assert run.ok is True and run.result_count == 5
    assert run.work_item_id == item.id
    assert run.engine == "duckduckgo"  # the engine that answered


# ------------------------------------------------------- payload rules


def test_search_run_without_query_dead_letters(session):
    item = WorkItem(job_type="SEARCH_RUN", payload={})
    session.add(item)
    session.flush()
    assert _execute(session, item) == "dead"
    session.refresh(item)
    assert item.status == "dead"
    assert "query" in (item.error or "")


def test_source_seed_requires_a_known_kind(session):
    item = WorkItem(job_type="SOURCE_SEED", payload={"kind": "wikipedia"})
    session.add(item)
    session.flush()
    assert _execute(session, item) == "dead"
    session.refresh(item)
    assert "kind" in (item.error or "")
    item2 = WorkItem(job_type="SOURCE_SEED", payload={})
    session.add(item2)
    session.flush()
    assert _execute(session, item2) == "dead"


# ------------------------------------------------------- SEARCH_RUN unit


def test_search_run_handler_uses_the_router_seam(session, monkeypatch):
    """The handler routes through run_query with the injected router."""
    import buyerintel.pipeline.jobs.door_b as door_b

    fake = _FakeRouter(
        [
            SearchResult(engine="ddg", title="ACME Spices", url="https://acme-spices.com/"),
        ]
    )
    monkeypatch.setattr(door_b, "_make_search", lambda s: fake)

    item = WorkItem(job_type="SEARCH_RUN", payload={"query": "spices"})
    session.add(item)
    session.flush()
    assert _execute(session, item) == "done"
    companies = session.scalars(select(Company)).all()
    assert len(companies) == 1
    assert companies[0].canonical_name


def test_engine_hints_lead_the_routed_order(session, monkeypatch):
    """The `engines` payload key reaches the router as hints."""
    seen = {}

    class HintRouter(_FakeRouter):
        def search(
            self, query, *, query_type="general", country=None, engines=None, max_results=10
        ):
            seen["engines"] = engines
            return super().search(
                query,
                query_type=query_type,
                country=country,
                engines=engines,
                max_results=max_results,
            )

    import buyerintel.pipeline.jobs.door_b as door_b

    monkeypatch.setattr(
        door_b,
        "_make_search",
        lambda s: HintRouter(
            [SearchResult(engine="bing", title="X", url="https://x-spices.example/")]
        ),
    )
    item = WorkItem(job_type="SEARCH_RUN", payload={"query": "spices", "engines": ["bing"]})
    session.add(item)
    session.flush()
    assert _execute(session, item) == "done"
    assert seen["engines"] == ["bing"]


# ------------------------------------------------------- SOURCE_SEED


def test_source_seed_with_query_keeps_only_its_kind(session, monkeypatch):
    import buyerintel.pipeline.jobs.door_b as door_b

    fake = _FakeRouter(_rows())
    monkeypatch.setattr(door_b, "_make_search", lambda s: fake)
    item = WorkItem(job_type="SOURCE_SEED", payload={"kind": "expo", "query": "herbs trade fair"})
    session.add(item)
    session.flush()
    assert _execute(session, item) == "done"
    sources = session.scalars(select(Source)).all()
    assert {s.kind for s in sources} == {"expo"}  # only the asked kind
    probes = session.scalars(select(WorkItem).where(WorkItem.job_type == "SOURCE_PROBE")).all()
    assert len(probes) == 1
    # the company_site result is counted but NOT routed into intake
    assert session.scalars(select(Company)).all() == []
    run = session.scalar(select(SearchRun))
    assert run.classified["company_site"] == 1


def test_source_seed_calendar_sweep_queries_per_product(session, monkeypatch):
    """s7.2 method 4: kind='expo', no query -> planner queries of purpose
    find_sources for the target country, keeping only expo_page."""
    import buyerintel.pipeline.jobs.door_b as door_b

    fake = _FakeRouter(_rows())
    monkeypatch.setattr(door_b, "_make_search", lambda s: fake)
    monkeypatch.setattr(door_b, "_product_terms", lambda s: ["herbs"])

    item = WorkItem(job_type="SOURCE_SEED", payload={"kind": "expo", "country": "Germany"})
    session.add(item)
    session.flush()
    assert _execute(session, item) == "done"
    sources = session.scalars(select(Source)).all()
    assert {s.kind for s in sources} == {"expo"}
    # one search_run per planned query (the s8.4 sourcing contexts)
    runs = session.scalars(select(SearchRun)).all()
    assert len(runs) >= 1
    assert all(r.country == "Germany" for r in runs)


def test_source_seed_sweep_without_a_country_is_truthful(session):
    """No query AND no country configured -> nothing invented: a truthful
    no-op (the target-country list has no config source; DECISIONS)."""
    item = WorkItem(job_type="SOURCE_SEED", payload={"kind": "expo"})
    session.add(item)
    session.flush()
    assert _execute(session, item) == "done"
    session.refresh(item)
    assert "country" in (item.result or {}).get("summary", "") or "country" in json.dumps(
        item.result or {}
    )
    assert session.scalars(select(Source)).all() == []


# --------------------------------------------------- social attach rule


def test_social_profile_attaches_only_to_a_matching_run_company(session, monkeypatch):
    import buyerintel.pipeline.jobs.door_b as door_b

    fake = _FakeRouter(
        [
            SearchResult(
                engine="ddg", title="Kräuter Müller GmbH", url="https://kraeuter-mueller.de/"
            ),
            SearchResult(
                engine="ddg",
                title="Kräuter Müller GmbH",
                url="https://www.linkedin.com/company/kraeuter-muller",
            ),
            SearchResult(
                engine="ddg",
                title="Someone Else",
                url="https://www.linkedin.com/company/someone-else",
            ),
        ]
    )
    monkeypatch.setattr(door_b, "_make_search", lambda s: fake)
    item = WorkItem(job_type="SEARCH_RUN", payload={"query": "kräuter"})
    session.add(item)
    session.flush()
    assert _execute(session, item) == "done"
    companies = session.scalars(select(Company)).all()
    assert len(companies) == 1
    socials = session.scalars(select(ContactPoint).where(ContactPoint.kind == "social")).all()
    assert len(socials) == 1  # the matching one only
    assert socials[0].owner_id == companies[0].id
    run = session.scalar(select(SearchRun))
    assert run.classified["social_profile"] == 2  # both counted


# ------------------------------------- RouterStats.used + engine hints


def test_router_stats_record_used_engines(session, monkeypatch):
    """run_query stores the engine(s) that answered on the search_run."""
    _fake_engine(monkeypatch)
    from buyerintel.search.run_query import run_query

    report = run_query(session, query="anything", max_results=5)
    assert report.search_run_id is not None
    run = session.get(SearchRun, report.search_run_id)
    assert run.engine == "duckduckgo"


# ---------------------------------------- expo name-to-official-site


def _seed_expo(session, name, country="Germany"):
    expo = Expo(name=name, country=country, status="unknown")
    session.add(expo)
    session.flush()
    return expo


def _fake_fetch_ladder(html):
    """A FetchLadder replacement: every fetch returns the same html."""

    class _Ladder:
        def __init__(self, *args, **kwargs):
            pass

        def fetch(self, u, **kw):
            from buyerintel.enrich.fetch import FetchResult

            return FetchResult(url=u, html=html, rung="L1", from_cache=False)

    return _Ladder()


def test_find_expo_sites_sets_website_on_the_verified_top_result(session, monkeypatch):
    from buyerintel.sources.expo_sites import find_expo_sites

    expo = _seed_expo(session, "BioFach")
    fake = _FakeRouter(
        [
            SearchResult(
                engine="ddg",
                title="BioFach 2026 - the organic fair",
                url="https://www.biofach.de/en/exhibitors",
            ),
            SearchResult(
                engine="ddg", title="Nuremberg travel guide", url="https://www.nuernberg.travel/en/"
            ),
        ]
    )
    monkeypatch.setattr("buyerintel.sources.expo_sites._make_search", lambda s: fake)
    monkeypatch.setattr(
        "buyerintel.sources.expo_sites._make_fetch_ladder",
        lambda s: _fake_fetch_ladder("<html><title>BioFach exhibitors list</title></html>"),
    )
    summary = find_expo_sites(session)
    # the stems migration also seeded 8 config-expo rows (verified test:
    # the 'biofach' stem matches the fake title too) - assert the specifics
    assert summary["verified"] >= 1
    session.expire(expo)
    assert expo.website == "https://www.biofach.de/en/exhibitors"
    assert expo.source_id is not None
    source = session.get(Source, expo.source_id)
    assert source.kind == "expo" and source.discovered_via == "search"


def test_find_expo_sites_never_writes_an_unverified_url(session, monkeypatch):
    from buyerintel.sources.expo_sites import find_expo_sites

    expo = _seed_expo(session, "BioFach")
    fake = _FakeRouter(
        [
            SearchResult(
                engine="ddg", title="Totally unrelated page", url="https://www.nuernberg.travel/en/"
            ),
        ]
    )
    monkeypatch.setattr("buyerintel.sources.expo_sites._make_search", lambda s: fake)
    # the page loads but its title shares no tokens with the expo name
    monkeypatch.setattr(
        "buyerintel.sources.expo_sites._make_fetch_ladder",
        lambda s: _fake_fetch_ladder("<html><title>Nuremberg travel guide</title></html>"),
    )
    summary = find_expo_sites(session)
    assert summary["verified"] == 0 and summary["unverified"] >= 1
    session.expire(expo)
    assert expo.website is None  # never write from memory
    assert expo.status == "unknown"
    assert session.scalars(select(Source)).all() == []


def test_sources_seed_cli_runs_the_name_searches(tmp_path, monkeypatch):
    """`buyerintel sources-seed` now also runs the official-site searches
    (s7.2 method 1) after the stems migration."""
    from typer.testing import CliRunner

    import buyerintel.db.engine as db_engine
    from buyerintel.cli import app
    from buyerintel.db.engine import get_engine, init_db
    from buyerintel.db.models import Expo

    url = f"sqlite:///{tmp_path / 'seed.db'}"
    monkeypatch.setenv("BUYERINTEL_DB_URL", url)
    monkeypatch.setattr(db_engine, "_engine", None)
    monkeypatch.setattr(db_engine, "_session_factory", None)
    init_db(get_engine(url))
    s = db_engine.get_session(url)
    s.add(Expo(name="BioFach", country="Germany", status="unknown"))
    s.commit()
    s.close()

    monkeypatch.setattr(
        "buyerintel.sources.expo_sites.find_expo_sites",
        lambda sess, **kw: {"verified": 1, "unverified": 0, "skipped": 0},
    )
    result = CliRunner().invoke(app, ["sources-seed"])
    assert result.exit_code == 0, result.output
    assert "official-site searches" in result.output


# ----------------------------------------------------- registration


def test_door_b_jobs_registered():
    assert REGISTRY["SEARCH_RUN"] is not None
    assert REGISTRY["SOURCE_SEED"] is not None
