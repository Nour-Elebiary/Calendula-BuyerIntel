"""FETCH LADDER v2 + JOB DEFERRAL tests (05_M10 section 10.1 + task
M10.5.5 - tests BEFORE the code).

Three deliverables:

1. `FetchLadder.fetch` gains section 10.1's optional arguments
   (purpose, session_key, country, host_class, actions, accept); ANY of
   them routes the call through `AccessClient.get` (the loop of 10.2,
   the rungs of build_rungs, the real picker of 7.3 + 8.3). Without
   them, `FetchLadder(session).fetch(url)` behaves EXACTLY as today
   (A8's verbatim example - the old ladder stays the default path; the
   two reading deviations are in DECISIONS).
2. A `Deferred` raised inside a fetch/search flows OUT of the helper
   functions (the broad `except Exception` handlers re-raise it) to
   the job handler.
3. Every fetching/searching job handler catches `Deferred` and turns
   it into `JobOutcome(status='retry', run_after=until)` via
   `_defer.deferred_outcome` - the worker defers the item without
   consuming an attempt (the acceptance's job-level test).

A7: no network - every rung/ladder/search is a fake; the one
integration test uses a fake rung through the REAL client.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from buyerintel.access.types import Deferred
from buyerintel.enrich.fetch import (
    BlockedError,
    FetchLadder,
    FetchResult,
)
from buyerintel.timeutil import utcnow

URL = "https://shop.example/list"
NOW = utcnow()


# ------------------------------------------------- the FetchLadder (10.1)

class FakeClient:
    """Stands in for AccessClient: records the construction + get()."""

    instances: list[FakeClient] = []
    get_calls: list[tuple] = []
    answer: FetchResult | None = None
    error: Exception | None = None

    def __init__(self, session, config=None, *, rungs=None,
                 pick_context=None, report=None, **kw):
        self.session = session
        self.config = config
        self.rungs = rungs
        self.pick_context = pick_context
        self.report = report
        FakeClient.instances.append(self)

    def get(self, url, **kwargs):
        FakeClient.get_calls.append((url, kwargs))
        if FakeClient.error is not None:
            raise FakeClient.error
        assert FakeClient.answer is not None
        return FakeClient.answer


@pytest.fixture()
def fake_client(monkeypatch):
    FakeClient.instances = []
    FakeClient.get_calls = []
    FakeClient.answer = FetchResult(url=URL, html="<html>v2 ok</html>",
                                    rung=1)
    FakeClient.error = None
    import buyerintel.access.client as client_mod

    monkeypatch.setattr(client_mod, "AccessClient", FakeClient)
    return FakeClient


@pytest.fixture()
def ladder(session):
    return FetchLadder(session, config={"ladder": {
        "rung2_scrapling_stealth": True,
        "rung3_scrapling_dynamic": True,
        "rung4_botasaurus": False,
        "rung5_flaresolverr": False,
        "rung6_captcha": False,
    }})


def test_fetch_without_v2_args_keeps_the_old_ladder(session, ladder,
                                                    monkeypatch,
                                                    fake_client):
    """A8 verbatim: FetchLadder(session).fetch(url) behaves as today -
    the old rung functions run, AccessClient is never built."""
    import buyerintel.enrich.fetch as fetch_mod

    monkeypatch.setattr(fetch_mod, "_rung1_direct",
                        lambda url, timeout=None: "<html>old path</html>")
    out = ladder.fetch(URL)
    assert out.rung == 1 and "old path" in out.html
    assert fake_client.instances == []


@pytest.mark.parametrize("kw", [
    {"purpose": "page"},
    {"session_key": "run-1"},
    {"country": "DE"},
    {"host_class": "google_serp"},
    {"actions": ["scroll_feed"]},
    {"accept": lambda html: True},
])
def test_each_v2_argument_routes_through_the_client(session, ladder,
                                                    monkeypatch,
                                                    fake_client, kw):
    ladder.fetch(URL, **kw)
    assert len(fake_client.instances) == 1
    client = fake_client.instances[0]
    assert client.session is session
    assert client.config is not None           # the real AccessConfig
    assert isinstance(client.rungs, dict) and client.rungs
    assert callable(client.pick_context)
    assert callable(client.report)
    url, kwargs = fake_client.get_calls[0]
    assert url == URL
    for key, value in kw.items():
        assert kwargs[key] == value


@pytest.mark.parametrize("kw", [
    {"min_visible_chars": 500},
    {"only_rung": 1},
])
def test_the_old_signature_does_not_delegate(session, ladder, monkeypatch,
                                             fake_client, kw):
    """min_visible_chars/only_rung/page_action are the OLD signature
    (M9.3.3/M10.4.1) - they keep the old ladder (A8; the capture tools
    depend on only_rung)."""
    import buyerintel.enrich.fetch as fetch_mod

    monkeypatch.setattr(fetch_mod, "_rung1_direct",
                        lambda url, timeout=None:
                        "<html><body>" + "old " * 200 + "</body></html>")
    out = ladder.fetch(URL, **kw)
    assert out.rung == 1 and fake_client.instances == []


def test_v2_accesserror_still_a_blockederror(ladder, fake_client):
    """10.1: AccessError subclasses BlockedError - an every-rung-failed
    v2 fetch keeps every existing `except BlockedError` working."""
    from buyerintel.access.types import AccessError

    fake_client.error = AccessError("network", [])
    with pytest.raises(BlockedError) as exc_info:
        ladder.fetch(URL, purpose="page")
    assert isinstance(exc_info.value, AccessError)


def test_v2_deferred_propagates_to_the_job(ladder, fake_client):
    """Deferred is NOT a BlockedError - it flows out of fetch() for the
    job handler to catch."""
    from buyerintel.access.types import Deferred

    until = NOW + timedelta(minutes=30)
    fake_client.error = Deferred(until, "breaker open")
    with pytest.raises(Deferred) as exc_info:
        ladder.fetch(URL, purpose="page")
    assert exc_info.value.until == until


def test_the_v2_loop_runs_for_real_with_a_fake_rung(session, ladder,
                                                    monkeypatch, tmp_path):
    """The delegation wiring end to end: the REAL AccessClient + the
    real picker over a fake rung - one call, the FetchResult with the
    attempt list."""
    from buyerintel.access import memory as memory_mod

    monkeypatch.setattr(memory_mod, "DEFAULT_PATH",
                        tmp_path / "memory.json")

    def fake_rung1(url, ctx):
        from buyerintel.access.client import RungResponse

        return RungResponse(html=("<html><body>" + "v2 page " * 100
                                  + "</body></html>"), status=200)

    import buyerintel.access.rungs as rungs_mod

    monkeypatch.setattr(rungs_mod, "build_rungs",
                        lambda **kw: {1: fake_rung1})
    out = ladder.fetch(URL, purpose="page")
    assert out.rung == 1 and "v2 page" in out.html
    assert out.attempts and out.attempts[0].outcome == "ok"


# ------------------------------------------------- the real picker (7.3+8.3)

def test_make_pick_context_picks_proxy_and_profile(session, monkeypatch):
    from buyerintel.access.config import AccessConfig, ProxiesConfig
    from buyerintel.access.selection import make_pick_context
    from buyerintel.db.models import Proxy

    session.add(Proxy(id=1, url_hash="h1", status="active",
                      country="DE"))
    session.commit()
    config = AccessConfig(mode="auto",
                          proxies=ProxiesConfig(per_host={
                              "shop.example": "pool"}))
    pick = make_pick_context(session, config)
    proxy, profile = pick(URL, "shop.example", country=None,
                          session_key=None, exclude=(), now=NOW)
    assert proxy is not None and proxy.id == 1
    # the client's contract: the profile is the SPEC dict (it carries
    # its id and user agent)
    assert profile.get("user_agent") and isinstance(profile.get("id"), int)
    # the sticky binding (7.3.3): the same session_key -> the same proxy
    proxy2, _profile2 = pick(URL, "shop.example", country=None,
                             session_key="run-1", exclude=(), now=NOW)
    proxy3, _profile3 = pick(URL, "shop.example", country=None,
                             session_key="run-1", exclude=(), now=NOW)
    assert proxy2.id == proxy3.id


def test_make_pick_context_direct_mode_goes_direct(session):
    from buyerintel.access.config import AccessConfig
    from buyerintel.access.selection import make_pick_context

    pick = make_pick_context(session, AccessConfig(mode="direct"))
    proxy, profile = pick(URL, "shop.example")
    assert proxy is None                       # direct


def test_make_report_feedback(session, monkeypatch):
    from buyerintel.access.config import AccessConfig, ProxiesConfig
    from buyerintel.access.selection import make_report
    from buyerintel.db.models import Proxy

    session.add(Proxy(id=1, url_hash="h1", status="active"))
    session.commit()
    config = AccessConfig(proxies=ProxiesConfig())
    report = make_report(session, config)
    proxy = session.get(Proxy, 1)
    outcome = report(proxy, "shop.example", "ok")
    session.commit()
    assert outcome in ("ok", "recorded")       # the report ran


# -------------------------------------- the Deferred pass-through (helpers)

class DeferredLadder:
    """A FetchLadder stand-in whose fetch always defers."""

    def __init__(self, session, config=None):
        pass

    def fetch(self, url, **kw):
        raise Deferred(until=NOW + timedelta(minutes=30),
                       reason="breaker open on shop.example")


def test_probe_load_page_lets_deferred_through(session, monkeypatch):
    from buyerintel.sources import probe

    monkeypatch.setattr(probe, "FetchLadder", DeferredLadder)
    with pytest.raises(Deferred):
        probe._load_page(session, URL, ladder_config=None, render=None)


def test_probe_ladder_fetch_lets_deferred_through(session, monkeypatch):
    """The sub-page fetch closure converts BlockedError to RuntimeError -
    a Deferred must NEVER become one (it is not a block)."""
    from buyerintel.sources import probe

    monkeypatch.setattr(probe, "FetchLadder", DeferredLadder)
    fetch = probe._ladder_fetch(session, None)
    with pytest.raises(Deferred):
        fetch(URL)


def test_expo_refresh_fetch_lets_deferred_through(session, monkeypatch):
    from types import SimpleNamespace

    from buyerintel.sources import expo_refresh

    monkeypatch.setattr(expo_refresh, "FetchLadder", DeferredLadder)
    with pytest.raises(Deferred):
        expo_refresh._fetch_website(session,
                                    SimpleNamespace(website=URL), None)


def test_profile_follow_lets_deferred_through(session, monkeypatch):
    from buyerintel.intake import profile_follow

    monkeypatch.setattr(profile_follow, "_profile_url",
                        lambda s, c: URL)
    monkeypatch.setattr(profile_follow, "FetchLadder", DeferredLadder)
    with pytest.raises(Deferred):
        profile_follow.follow_profile(session, None)   # type: ignore[arg-type]


def test_domain_find_verify_lets_deferred_through(session, monkeypatch):
    """The verify fetch (s5.5 item 4) inside find_domain: a Deferred
    must reach the handler, not be eaten by the 'failures add nothing'
    loop."""
    from types import SimpleNamespace

    from buyerintel.db.models import Company
    from buyerintel.intake import domain_find

    company = Company(country="Germany",
                      canonical_name="Acme Natur GmbH")
    session.add(company)
    session.commit()

    def one_result(query, **kw):
        return [SimpleNamespace(url=URL, title="Acme Natur", snippet="s")], {}

    search = SimpleNamespace(search=one_result)
    monkeypatch.setattr("buyerintel.enrich.fetch.FetchLadder",
                        DeferredLadder)
    with pytest.raises(Deferred):
        domain_find.find_domain(session, company, search=search,
                                llm=None)


def test_name_guess_lets_deferred_through(session, monkeypatch):
    from types import SimpleNamespace

    from buyerintel.enrich import engine

    company = SimpleNamespace(attributes={"a": {"name_guess": True}},
                              display_name=None, domain="shop.example",
                              id=1, canonical_name=None)
    monkeypatch.setattr("buyerintel.enrich.fetch.FetchLadder",
                        DeferredLadder)
    with pytest.raises(Deferred):
        engine.fix_name_guess(session, company)


# -------------------------------------------- the job-level catch (10.1)

FETCHING_SEARCHING_HANDLERS = [
    # door_a: the fetch jobs
    ("SOURCE_PROBE", "buyerintel.pipeline.jobs.door_a", "source_probe"),
    ("MINE_SOURCE", "buyerintel.pipeline.jobs.door_a", "mine_source_job"),
    ("EXPO_REFRESH", "buyerintel.pipeline.jobs.door_a", "expo_refresh_job"),
    ("PROFILE_FOLLOW", "buyerintel.pipeline.jobs.door_a",
     "profile_follow_job"),
    ("DOMAIN_FIND", "buyerintel.pipeline.jobs.door_a", "domain_find_job"),
    # door_b: the search jobs
    ("SEARCH_RUN", "buyerintel.pipeline.jobs.door_b", "search_run_job"),
    ("SOURCE_SEED", "buyerintel.pipeline.jobs.door_b", "source_seed_job"),
    # enrich: the jobs whose stages fetch
    ("ENRICH_LIGHT", "buyerintel.pipeline.jobs.enrich", "enrich_light_job"),
    ("ENRICH_DEEP", "buyerintel.pipeline.jobs.enrich", "enrich_deep_job"),
    ("PEOPLE", "buyerintel.pipeline.jobs.enrich", "people_job"),
]


def test_every_fetching_searching_handler_catches_deferred():
    """10.1: 'every job that fetches or searches catches Deferred' -
    the catches_deferred decorator is ON each of them (functools.wraps
    leaves __wrapped__)."""
    import importlib

    from buyerintel.pipeline.registry import REGISTRY

    for job_type, module_name, fn_name in FETCHING_SEARCHING_HANDLERS:
        fn = getattr(importlib.import_module(module_name), fn_name)
        assert getattr(fn, "__wrapped__", None) is not None, (
            f"{fn_name} does not catch Deferred")
        assert REGISTRY[job_type] is fn, (
            f"{job_type} registered a handler without the catch")


def test_source_probe_job_deferred_becomes_retry(session, monkeypatch):
    """THE ACCEPTANCE, job level: a Deferred raised deep inside a
    fetching job becomes JobOutcome(status='retry', run_after=until)."""
    from types import SimpleNamespace

    from buyerintel.pipeline.jobs.door_a import source_probe
    from buyerintel.pipeline.worker import JobOutcome
    from buyerintel.sources.registry import upsert_source

    source = upsert_source(session, URL, kind="expo")
    session.commit()
    monkeypatch.setattr("buyerintel.sources.probe.FetchLadder",
                        DeferredLadder)
    outcome = source_probe(session, SimpleNamespace(
        entity_id=source.id, payload={}))
    assert isinstance(outcome, JobOutcome)
    assert outcome.status == "retry"
    assert outcome.run_after > NOW
    assert outcome.result["deferred"] is True
    assert "breaker open" in outcome.result["error"]


def test_search_run_job_deferred_becomes_retry(session, monkeypatch):
    from types import SimpleNamespace

    from buyerintel.pipeline.jobs.door_b import search_run_job
    from buyerintel.pipeline.worker import JobOutcome

    def deferring_run_query(*a, **kw):
        raise Deferred(until=NOW + timedelta(minutes=15),
                       reason="quota exhausted, back at reset")

    monkeypatch.setattr("buyerintel.search.run_query.run_query",
                        deferring_run_query)
    outcome = search_run_job(session, SimpleNamespace(
        entity_id=1, id=7, payload={"query": "herbs importer"}))
    assert isinstance(outcome, JobOutcome)
    assert outcome.status == "retry"
    assert "quota exhausted" in outcome.result["error"]


def test_enrich_light_job_deferred_becomes_retry(session, monkeypatch):
    """An enrich job's fetch deferral reaches the handler too (the
    fix_name_guess path re-raises it)."""
    from types import SimpleNamespace

    from buyerintel.db.models import Company
    from buyerintel.pipeline.jobs.enrich import enrich_light_job
    from buyerintel.pipeline.worker import JobOutcome

    company = Company(country="Germany",
                      canonical_name="Acme Natur GmbH",
                      domain="shop.example",
                      attributes={"intake": {"name_guess": True}})
    session.add(company)
    session.commit()

    def no_stages(self, company, stages):
        return {}

    monkeypatch.setattr("buyerintel.enrich.engine.EnrichEngine.run_stages",
                        no_stages)
    monkeypatch.setattr("buyerintel.enrich.fetch.FetchLadder",
                        DeferredLadder)
    outcome = enrich_light_job(session, SimpleNamespace(
        entity_id=company.id, payload={}))
    assert isinstance(outcome, JobOutcome)
    assert outcome.status == "retry"
    assert outcome.result["deferred"] is True


def test_the_worker_defers_the_real_fetching_job(session_factory,
                                                 monkeypatch):
    """The full flow: the REAL SOURCE_PROBE handler (with its catch)
    through the real worker - the item is deferred, never failed, and
    the attempt is not consumed."""
    from buyerintel.db.models import Source, WorkItem
    from buyerintel.pipeline.queue import enqueue
    from buyerintel.pipeline.worker import run_worker
    from buyerintel.sources.registry import upsert_source

    s = session_factory()
    upsert_source(s, URL, kind="expo")
    s.commit()
    item_id = enqueue(s, "SOURCE_PROBE", entity_type="source",
                      entity_id=s.query(Source).one().id,
                      dedupe_key="probe:defer")
    s.commit()
    s.close()

    import buyerintel.sources.probe as probe_mod

    monkeypatch.setattr(probe_mod, "FetchLadder", DeferredLadder)
    stats = run_worker(session_factory, worker_id="w", once=True)
    assert stats["deferred"] == 1 and stats["dead"] == 0
    s2 = session_factory()
    row = s2.get(WorkItem, item_id)
    assert row.status == "queued"
    assert row.attempts == 0                   # not consumed (S3)
    assert "breaker open" in (row.error or "")
    s2.close()
