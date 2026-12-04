"""The end-to-end test (04_M9 s12.1, task M9.7.5) EXTENDED by M10.9.4
with the fake access layer - "the definition of 'the pipeline works'".

A temporary SQLite database, a local http.server thread serving the
fixture sites, a scripted search router (the door B results and the
DOMAIN_FIND candidates), a fake LLM, and the fake access layer (the
FetchLadder.fetch dispatcher: the LOCAL server's URLs go through the
real rung-1 HTTP; every other URL is a scripted page or a 404). No
internet (A7); the whole file must finish well under 90 seconds.

12.1's sequence (one test): Door A (the 12-row expo table: 4 rows with
name+website+email, 4 profile-link rows, 3 website-only rows + ONE row
repeating the first with different casing -> 12 appearances, 11
companies), Door B (scripted results: one company site, one directory,
one expo, two junk), Door C (the messy CSV + the names-only sheet),
the Gates, the Idempotency (the sequence again) and the Promotion (a
text change + a re-score to tier 1 enqueues and runs PEOPLE).

M10.9.4's five access-layer scenarios (each its own test):
- an engine blocked then the next engine used (the real router with
  fake module-level adapters);
- every engine blocked giving a DEFERRED job that resumes (the fetch
  raises Deferred once - the job re-queues and completes);
- a Maps plan producing rows through intake (fake MAPS_PLAN/MAPS_SEARCH
  handlers, registered and REMOVED - the real ones are M10.8.5);
- a challenge solved by a fake solver and its cookies reused on the
  next request (AccessClient, the 8.4 session store);
- the breaker opening (three challenges -> Deferred, persisted).

The 4/4/4 + duplicate composition: the spec's hard asserts (11
companies, 12 appearances, 4 profile-link companies) are only all
satisfiable with 12 ROWS (the duplicate being one of the 12) - logged
in DECISIONS M10.9.4.
"""
from __future__ import annotations

import sys
import threading
from dataclasses import dataclass, field
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from sqlalchemy import or_, select

import buyerintel.pipeline.jobs  # noqa: F401 - registers the real handlers
import buyerintel.pipeline.jobs.door_a as door_a
import buyerintel.pipeline.jobs.door_b as door_b
import buyerintel.pipeline.jobs.enrich as enrich_mod
from buyerintel.catalog import seed_products
from buyerintel.db.models import (
    Company,
    CompanyStage,
    ContactPoint,
    Expo,
    ExpoAppearance,
    Person,
    ScrapeRun,
    SearchRun,
    Source,
    SourceRecord,
    WorkItem,
)
from buyerintel.enrich.engine import EnrichEngine
from buyerintel.enrich.fetch import FetchLadder
from buyerintel.pipeline.queue import enqueue
from buyerintel.pipeline.registry import REGISTRY
from buyerintel.pipeline.worker import JobOutcome, NextJob, run_worker
from buyerintel.score.personas import sync_personas
from buyerintel.score.rules import load_context
from buyerintel.search.adapters.base import SearchResult
from buyerintel.timeutil import utcnow

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ENGINE_CFG = {
    "stages": {"prescore_threshold": 0.0},   # nothing excluded: the e2e
    "crawl": {"discover_paths": [""], "max_pages": 6},
    # the tag extraction (extract_tags: keyword in the page text ->
    # the tag) produces the persona keywords + SKU names the scoring
    # haystack (tags/aliases/names - NOT page text) needs
    "tags": {"spice importer": ["spice importer"], "bulk": ["bulk"],
             "wholesaler": ["wholesaler"], "basil": ["basil"],
             "cumin": ["cumin"]},
    "ladder": {
        "rung2_scrapling_stealth": False,
        "rung3_scrapling_dynamic": False,
        "rung4_botasaurus": False,
        "rung5_flaresolverr": False,
        "rung6_captcha": False,
    },
    "social": {"platforms": {}, "max_results_per_platform": 3},
    "jobs": {"role_keywords": ["purchasing"], "max_results": 5},
    "people": {},
}

# score thresholds: TIER3 = everything scores tier 3 (the e2e's start -
# no people stage); TIER1 = everything scores tier 1 (the promotion
# flip: a re-score to tier 1 enqueues and runs PEOPLE)
TIER1 = {"tier1": {"min_total": 0, "min_product_fit": 0}}
TIER3 = {"tier3": {"max_total": 999}}

# (distinctive token, display name, domain, email, profile_path, booth)
EXHIBITORS = [
    ("alpha", "Alpha Gewürze GmbH", "alpha-gewuerze.example",
     "info@alpha.example", None, "B1"),
    ("beta", "Beta Handel AG", "beta-handel.example",
     "info@beta.example", None, "B2"),
    ("gamma", "Gamma Import Ltd", "gamma-import.example",
     "info@gamma.example", None, "B3"),
    ("delta", "Delta Foods GmbH", "delta-foods.example",
     "info@delta.example", None, "B4"),
    ("epsilon", "Epsilon Trading BV", "epsilon-trading.example", None,
     None, "B5"),
    ("nandi", "Nandi Spices Ltd", "nandi-spices.example", None, None, "B6"),
    ("zeta", "Zeta Kraeuter eK", "zeta-krauter.example", None, None, "B7"),
    ("eta", "Eta Kraeuterhandel", "eta-kraeuterhandel.example", None,
     "profile10.html", "B8"),
    ("theta", "Theta Spices WHS", "theta-spices.example", None,
     "profile11.html", "B9"),
    ("iota", "Iota Foods GmbH", "iota-foods.example", None,
     "profile12.html", "B10"),
    ("kappa", "Kappa Herbs Co", "kappa-herbs.example", None,
     "profile13.html", "B11"),
]
# the 12th ROW: Alpha again, different casing (the duplicate that merges)
# with a DIFFERENT booth - a distinct appearance row (the uniqueness key
# is company+edition+booth)
DUP_NAME = "ALPHA GEWÜRZE GMBH"

_PROFILE_SOURCE = FetchLadder.fetch   # the REAL fetch (the local server)


def _site_page(name: str, email: str | None) -> str:
    mail = (f'<a href="mailto:{email}">{email}</a>'
            if email else "<p>No email published.</p>")
    # the body text carries the tag keywords (spice importer / bulk /
    # wholesaler / basil / cumin) - the tags the scoring haystack reads
    return f"""
<html><head><title>{name} - Home</title>
<meta property="og:site_name" content="{name}"></head>
<body><h1>{name}</h1>
<p>We are a spice importer and bulk wholesaler of basil, cumin and
dried herbs, packed for export.</p>
{mail}
<a href="https://www.linkedin.com/company/{name.split()[0].lower()}">LinkedIn</a>
</body></html>
"""


def _good_domain_page(name: str) -> str:
    """The page a domain-find verification fetch must find (the s5.5
    bonus: head tokens + the phone). The body carries the tag keywords
    like every company site (the persona match needs them)."""
    return f"""
<html><head><title>{name} - Herbal extracts</title></head>
<body><h1>{name}</h1>
<p>We are a spice importer and bulk wholesaler of basil, cumin and
dried herbs. Phone +49 30 123456.</p>
<a href="mailto:info@{name.split()[0].lower()}.example">info@{name.split()[0].lower()}.example</a>
<a href="https://www.linkedin.com/company/{name.split()[0].lower()}">LinkedIn</a>
</body></html>
"""


# the fake access layer's page map: url -> html (everything NOT on the
# local server). The company sites + the domain-find verification
# pages - keyed by the EXACT URLs the fake search and the rows carry.
COMPANY_PAGES = {}
for _token, _name, _domain, _email, _profile, _booth in EXHIBITORS:
    COMPANY_PAGES[f"https://{_domain}"] = _site_page(_name, _email)
for _name, _domain in (("Aurora Bio GmbH", "aurora-bio.example"),
                       ("Borealis Herbs OY", "borealis-herbs.example"),
                       ("Omega Bio GmbH", "omega-bio.example")):
    COMPANY_PAGES[f"https://{_domain}"] = _good_domain_page(_name)
# the door C CSV rows' sites (the gates need every domain company to
# reach a tier: reachable page + socials + persona/product keywords)
for _name, _domain, _email in (
        ("Kräuter World GmbH", "kraeuterworld.de", "info@kraeuterworld.de"),
        ("Bio Handels AG", "biohandels.at", "office@biohandels.at"),
        ("Spice Import Ltd", "spiceimport.co.uk", "sales@spiceimport.co.uk")):
    COMPANY_PAGES[f"https://{_domain}"] = _site_page(_name, _email)


def _profile_page(name: str, domain: str) -> str:
    """A D2-shaped profile page (JSON-LD Organization): the name, the
    company's own site and an email - the row PROFILE_FOLLOW feeds back
    carries the website and the email."""
    return f"""
<html><head><script type="application/ld+json">
{{"@context": "https://schema.org", "@type": "Organization",
 "name": "{name}", "url": "https://{domain}",
 "email": "contact@{domain}",
 "address": {{"@type": "PostalAddress", "addressLocality": "Hamburg",
             "addressCountry": "DE"}}}}
</script></head><body><h1>{name}</h1></body></html>
"""


def _expo_table(pbase: str) -> str:
    """The L1-shaped 12-row table (a Booth column: every row gets a
    DISTINCT booth, so the 12 rows are 12 appearance rows - the
    uniqueness key is company+edition+booth). The 4 profile-link rows
    have an EMPTY website cell and an ABSOLUTE profile URL on the
    SECOND server (a different host - so the follow never inherits the
    expo host's learned L1 recipe)."""
    rows = []
    for _token, name, domain, email, profile, booth in EXHIBITORS:
        website = "" if profile else f"https://{domain}"
        prof = f"{pbase}/{profile}" if profile else ""
        rows.append(
            f"<tr><td>{name}</td><td>Germany</td>"
            f"<td>{website}</td><td>{email or ''}</td>"
            f"<td>{prof}</td><td>{booth}</td></tr>")
    # the duplicate: Alpha, different casing, same website, ANOTHER booth
    rows.append(
        f"<tr><td>{DUP_NAME}</td><td>Germany</td>"
        f"<td>https://alpha-gewuerze.example</td>"
        f"<td>info@alpha.example</td><td></td><td>B12</td></tr>")
    return (
        "<html><body><table id='list'>"
        "<tr><th>Company</th><th>Country</th><th>Website</th>"
        "<th>Email</th><th>Profile</th><th>Booth</th></tr>"
        + "".join(rows) + "</table></body></html>")


class _RoutesHandler(BaseHTTPRequestHandler):
    routes: dict = {}

    def do_GET(self):
        entry = self.routes.get(self.path)
        if entry is None:
            self.send_error(404)
            return
        status, body = entry
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture()
def site_server():
    """TWO local servers: the expo/directory one and a profile-portal
    one on a DIFFERENT host (port) - the profile follow must not pick
    up the expo host's learned recipe (s7.5). The ports exist only
    after binding, so the pages carrying absolute URLs are built and
    registered AFTER the start (the handler reads the routes dict per
    request). Yields (base, pbase)."""
    def _make(host):
        routes: dict = {}
        handler = type("BoundRoutesHandler", (_RoutesHandler,),
                       {"routes": routes})
        srv = ThreadingHTTPServer((host, 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv, routes, f"http://{host}:{srv.server_address[1]}"

    srv, routes, base = _make("127.0.0.1")
    # a DIFFERENT loopback host: the profile follow must not inherit the
    # expo host's learned recipe (s7.5) - recipe lookup goes by host
    psrv, proutes, pbase = _make("127.0.0.2")
    try:
        routes["/expo/exhibitors.html"] = (200, _expo_table(pbase))
        for _token, name, domain, _email, profile, _booth in EXHIBITORS:
            if profile:
                proutes[f"/{profile}"] = (200, _profile_page(name, domain))
        # the door B sources' pages: NOT a list (under the L1/L3
        # thresholds) - the probes end dormant, no further mining
        routes["/directory.html"] = (
            200, "<html><body><h1>Directory</h1><p>About us.</p></body></html>")
        routes["/expo2.html"] = (
            200, "<html><body><h1>Expo</h1><p>A past edition.</p></body></html>")
        yield base, pbase
    finally:
        srv.shutdown()
        srv.server_close()
        psrv.shutdown()
        psrv.server_close()


class ScriptedSearch:
    """The fake router: the door B query returns the scripted results;
    the DOMAIN_FIND queries return the good candidate for 2 of the
    names-only companies and nothing for the others."""

    def __init__(self, doorb: list[SearchResult]):
        self.doorb = doorb
        self.queries: list[str] = []

    def search(self, query, *, query_type="general", country=None,
               max_results=10, language=None, **kw):
        self.queries.append(query)
        stats = SimpleNamespace(calls=1, used=["bing"], fallbacks=0,
                                cache_hits=0, misses=1, escalations=0,
                                unhealthy=[])
        q = query.lower()
        if "doorb" in q:
            return list(self.doorb), stats
        if "aurora" in q:
            return [SearchResult(
                engine="bing", title="Aurora Bio GmbH",
                url="https://aurora-bio.example/",
                snippet="Aurora Bio - herbal extracts")], stats
        if "borealis" in q:
            return [SearchResult(
                engine="bing", title="Borealis Herbs OY",
                url="https://borealis-herbs.example/",
                snippet="Borealis Herbs - dried herbs")], stats
        return [], stats


class FakeLLM:
    """complete_json stand-in (accepts in the review band)."""

    def complete_json(self, prompt, *, schema, task="bulk_extraction",
                      data_class="public", system=None, max_tokens=2048):
        return {"same_company": True, "confidence": 0.9, "reason": "same"}


def _wire(session_factory, monkeypatch, base, pbase, tmp_path):
    """The fake access layer: the class-wide FetchLadder.fetch
    dispatcher (the LOCAL servers' URLs -> the real rung-1 HTTP; the
    scripted pages; anything else a 404), the scripted search, the fake
    LLM, no browser render, the enrich engine with rungs 2+ disabled
    and TIER-1 thresholds (every scored company gets tier 1 and PEOPLE
    runs), and the learned-recipe dir pointed OUT of the repo (the
    mine's s7.5 learning writes into config/sites otherwise)."""
    del base, pbase                     # the dispatcher routes by host
    from buyerintel.sources import recipes as recipes_mod

    fake = ScriptedSearch([
        SearchResult(engine="bing", title="Omega Bio GmbH",
                     url="https://omega-bio.example/",
                     snippet="Omega Bio - organic wholesaler"),
        SearchResult(engine="bing", title="Herbal Suppliers Directory",
                     url="https://directories-portal.example/"
                         "herbal-suppliers-directory",
                     snippet="the suppliers directory"),
        SearchResult(engine="bing", title="Food Expo Hamburg",
                     url="https://expo-portal.example/food-expo/exhibitors",
                     snippet="the exhibitor list"),
        SearchResult(engine="bing", title="Search results",
                     url="https://www.google.com/search?q=herbs", snippet=""),
        SearchResult(engine="bing", title="Cart",
                     url="https://shop.example/cart", snippet=""),
    ])

    def dispatcher(self, url, **kw):
        host = urlsplit(url).hostname or ""
        if host in ("127.0.0.1", "127.0.0.2"):   # the local servers
            return _PROFILE_SOURCE(self, url, **kw)
        hit = COMPANY_PAGES.get(url) or COMPANY_PAGES.get(url.rstrip("/"))
        if hit is not None:
            from buyerintel.enrich.fetch import FetchResult

            return FetchResult(url=url, html=hit, rung=1)
        from buyerintel.enrich.fetch import BlockedError

        raise BlockedError(1, "404")

    monkeypatch.setattr(FetchLadder, "fetch", dispatcher)

    def fake_engine(s):
        return EnrichEngine(s, llm=None, search=fake, config=ENGINE_CFG)

    monkeypatch.setattr(enrich_mod, "_make_engine", fake_engine)
    monkeypatch.setattr("buyerintel.enrich.engine.fetch_archive_snapshots",
                        lambda domain, **kw: [])
    monkeypatch.setattr(recipes_mod, "DEFAULT_SITES_DIR",
                        tmp_path / "sites")
    # the MX lookups are a REAL DNS query per email (verify.has_mx) -
    # the e2e must be offline (A7) and the spec's 90-second budget
    # forbids spending real DNS timeout seconds inside the call; the
    # fake answers YES so the verdicts stay on the 'verified' branch
    # (both import sites: verify_email's own module and patterns')
    monkeypatch.setattr("buyerintel.enrich.verify.has_mx", lambda domain: True)
    monkeypatch.setattr("buyerintel.enrich.contacts.patterns.has_mx",
                        lambda domain: True)
    # the holehe OSINT sweep (ENRICH_DEEP, the owner's override) makes
    # ~120 outbound TLS requests per email - the seam is DESIGNED to be
    # monkeypatched in the suite ('never in the suite', its docstring);
    # unpatched it made 4,317 REAL SSL handshakes inside this test (the
    # A7 breach + the 100s+ call). A miss summary changes nothing, the
    # same shape a no-registration sweep returns.
    monkeypatch.setattr(
        "buyerintel.pipeline.jobs.enrich._holehe_check",
        lambda email, **kw: {"missing_package": False, "exists_on": []})
    monkeypatch.setattr(door_a, "_make_search", lambda s: fake)
    monkeypatch.setattr(door_b, "_make_search", lambda s: fake)
    monkeypatch.setattr(door_a, "_make_llm", lambda s: FakeLLM())
    monkeypatch.setattr(door_a, "_make_render", lambda: None)
    monkeypatch.setattr(enrich_mod, "_load_context",
                        lambda s: _ctx_with(TIER3))
    return fake


def _ctx_with(thresholds):
    ctx = load_context()
    ctx.thresholds = thresholds
    return ctx


@pytest.fixture(autouse=True)
def _isolated_access_memory(tmp_path, monkeypatch):
    """10.7's memory file never touches the repo's data/ during the
    tests - the module default is pointed at tmp_path."""
    from buyerintel.access import memory as memory_mod

    monkeypatch.setattr(memory_mod, "DEFAULT_PATH",
                        tmp_path / "memory.json")


@pytest.fixture(autouse=True)
def ontology_and_personas(session_factory):
    s = session_factory()
    seed_products(s)
    sync_personas(s)
    s.commit()
    s.close()


def _drain(factory):
    """Run the worker until the queue is empty."""
    return run_worker(factory, worker_id="e2e", once=True,
                      poll_interval=0.01, beat_interval=3600,
                      recover_interval=3600)


def _find(s, token: str) -> Company | None:
    return s.scalars(select(Company).where(or_(
        Company.canonical_name.contains(token),
        Company.display_name.contains(token)))).first()


def _run_door_a(s, base, *, year: int = 2026):
    """Register the expo site: the source, the Expo row + its edition,
    then probe, then mine WITH the expo payload (the appearances need
    expo=(name, year) - the probe's own next-job MINE carries none)."""
    from buyerintel.db.models import ExpoEdition
    from buyerintel.sources.registry import upsert_source

    source = s.scalars(select(Source).where(
        Source.url == f"{base}/expo/exhibitors.html")).first()
    if source is None:
        source = upsert_source(s, f"{base}/expo/exhibitors.html",
                               kind="expo")
    expo = s.scalars(select(Expo).where(
        Expo.name == f"Herb Expo {id(base)}")).first()
    if expo is None:
        expo = Expo(name=f"Herb Expo {id(base)}", source_id=source.id)
        s.add(expo)
        s.flush()
    if s.scalars(select(ExpoEdition).where(
            ExpoEdition.expo_id == expo.id,
            ExpoEdition.year == year)).first() is None:
        s.add(ExpoEdition(expo_id=expo.id, year=year))
    s.commit()
    return expo, year


def _run_door_b(s, dedupe):
    enqueue(s, "SEARCH_RUN", payload={
        "query": "herbal tea wholesale doorb", "query_type": "find_sources"},
        dedupe_key=dedupe, priority=50)
    s.commit()


def _run_door_c(s, tmp_path):
    from buyerintel.imports.batch import prepare_import, run_import_batch
    from buyerintel.intake.config import load_intake_config

    fixtures = Path(__file__).parent / "fixtures" / "imports"
    data_dir = tmp_path / "imports"
    for filename in ("messy_headers.csv", "names_only.csv"):
        prep = prepare_import(s, fixtures / filename, data_dir=data_dir,
                              config=load_intake_config())
        s.commit()
        run_import_batch(s, prep.batch, data_dir=data_dir,
                         config=load_intake_config())
    s.commit()


# ======================================================================
# 12.1: the doors, the gates, the idempotency, the promotion
# ======================================================================

def test_the_pipeline_end_to_end(session_factory, site_server, monkeypatch,
                                 tmp_path):
    base, _pbase = site_server
    _wire(session_factory, monkeypatch, base, _pbase, tmp_path)
    s = session_factory()
    expos_before = s.query(Expo).count()   # seed_products seeds 8

    # ---- Door A: mine WITH the expo payload first (the appearances
    # need expo=(name, year); the probe's own chained MINE carries no
    # expo_id and its re-intake is all skipped - harmless), then probe
    expo, year = _run_door_a(s, base)
    enqueue(s, "MINE_SOURCE", entity_type="source",
            entity_id=expo.source_id,
            payload={"expo_id": expo.id, "year": year},
            dedupe_key="e2e-mine", priority=60)
    enqueue(s, "SOURCE_PROBE", entity_type="source",
            entity_id=expo.source_id, dedupe_key="e2e-probe", priority=60)
    s.commit()
    _drain(session_factory)

    companies = s.query(Company).all()
    assert len(companies) == 11                     # the duplicate merged
    assert s.query(Expo).count() == expos_before + 1
    assert s.query(ExpoAppearance).count() == 12
    assert s.scalars(select(ScrapeRun).where(
        ScrapeRun.ok.is_(True))).all(), "no ok scrape_run"
    # the 4 profile-link companies got website AND email through
    # PROFILE_FOLLOW (full names - short tokens collide, e.g. 'eta'
    # matches 'Beta')
    for token in ("Eta Kraeuterhandel", "Theta Spices WHS",
                  "Iota Foods GmbH", "Kappa Herbs Co"):
        row = _find(s, token)
        assert row is not None and row.domain, f"{token}: no website"
        emails = s.scalars(select(ContactPoint).where(
            ContactPoint.owner_type == "company",
            ContactPoint.owner_id == row.id,
            ContactPoint.kind == "email")).all()
        assert emails, f"{token}: no email after the follow"

    # ---- Door B: the scripted results routed
    sources_before = s.query(Source).count()
    _run_door_b(s, "e2e-door-b")
    _drain(session_factory)
    run_ = s.scalars(select(SearchRun).order_by(
        SearchRun.id.desc())).first()
    assert run_ is not None and run_.ok is True
    assert run_.classified["company_site"] == 1
    assert run_.classified["directory_listing"] == 1
    assert run_.classified["expo_page"] == 1
    assert run_.classified["junk"] == 2
    assert s.query(Source).count() == sources_before + 2
    assert s.scalars(select(WorkItem).where(
        WorkItem.job_type == "SOURCE_PROBE")).all(), "no probe jobs"
    omega = _find(s, "omega")
    assert omega is not None                        # the one new company

    # ---- Door C: the messy CSV + the names-only sheet
    _run_door_c(s, tmp_path)
    _drain(session_factory)
    spice = _find(s, "spice import")
    assert spice is not None
    assert spice.domain and "spiceimport.co.uk" in spice.domain
    # the messy CSV's person row (Anna Mueller on Kraeuter World - the
    # canonical name keeps the umlaut, so the token is 'world')
    krauter = _find(s, "world")
    assert krauter is not None and krauter.domain, "krauter: no domain"
    assert s.scalars(select(Person).where(
        Person.company_id == krauter.id)).first() is not None, \
        "krauter: no person from the CSV"
    aurora = _find(s, "aurora")
    assert aurora is not None and aurora.domain, "aurora: no domain"
    assert "aurora-bio" in aurora.domain
    unverified = [c for c in s.query(Company).all()
                  if any("domain" in (n or "") for n in (c.needs or []))]
    assert unverified, "no company ended domain_unverified"

    # ---- Gates: after the queue is empty
    _drain(session_factory)                         # nothing left to do
    items = s.query(WorkItem).all()
    assert not [i for i in items if i.status in ("running", "queued")]
    assert not [i for i in items if i.status == "dead"]
    for c in s.query(Company).all():
        if not c.domain:
            continue
        stages = {st.stage: st.status for st in s.query(CompanyStage)
                  .filter_by(company_id=c.id).all()}
        assert stages.get("light") == "done", (c.canonical_name, stages)
        assert stages.get("score") == "done", (c.canonical_name, stages)
        assert c.tier is not None, c.canonical_name
        if c.tier in (1, 2):
            people = s.scalars(select(Person).where(
                Person.company_id == c.id)).first()
            assert (stages.get("people") == "done"
                    or people is not None), c.canonical_name

    # ---- Idempotency: the entire sequence again
    def _counts():
        return {
            "company": s.query(Company).count(),
            "contact": s.query(ContactPoint).count(),
            "appearance": s.query(ExpoAppearance).count(),
            "source_record": s.query(SourceRecord).count(),
            "source": s.query(Source).count(),
        }

    before = _counts()
    _run_door_a(s, base)
    enqueue(s, "MINE_SOURCE", entity_type="source",
            entity_id=expo.source_id,
            payload={"expo_id": expo.id, "year": year},
            dedupe_key="e2e-mine-2", priority=60)
    enqueue(s, "SOURCE_PROBE", entity_type="source",
            entity_id=expo.source_id, dedupe_key="e2e-probe-2", priority=60)
    s.commit()
    _run_door_b(s, "e2e-door-b-2")
    _run_door_c(s, tmp_path)
    _drain(session_factory)
    assert _counts() == before
    assert not [i for i in s.query(WorkItem).all() if i.status == "queued"]

    # ---- Promotion: a company's text changes, the re-score assigns
    # tier 1 (the context flips 3 -> 1), and a PEOPLE job appears+runs
    herb = _find(s, "epsilon")
    monkeypatch.setattr(enrich_mod, "_load_context",
                        lambda s_: _ctx_with(TIER1))
    herb.attributes = {"profile_text":
                       "leading importer of certified organic herbs, "
                       "ISO 9001, halal certified, global distributor"}
    s.commit()
    enqueue(s, "SCORE", entity_type="company", entity_id=herb.id,
            payload={"reason": "promotion"}, priority=70)
    s.commit()
    _drain(session_factory)
    people_jobs = s.scalars(select(WorkItem).where(
        WorkItem.job_type == "PEOPLE",
        WorkItem.entity_id == herb.id)).all()
    assert people_jobs, "no PEOPLE job after the promotion"
    assert all(j.status == "done" for j in people_jobs)
    s.close()


# ======================================================================
# M10.9.4's five access-layer scenarios
# ======================================================================

def test_engine_blocked_next_engine_used(session_factory, monkeypatch):
    """The real router with fake module-level adapters: duckduckgo is
    blocked -> bing answers (the fallback)."""
    from buyerintel.search import router as router_mod
    from buyerintel.search.adapters.base import EngineError
    from buyerintel.search.router import SearchRouter

    def blocked(query, *, max_results):
        raise EngineError("duckduckgo", "blocked")

    def ok(query, *, max_results):
        return [SearchResult(engine="bing", title="Omega Bio GmbH",
                             url="https://omega-bio.example/",
                             snippet="wholesaler")]

    monkeypatch.setattr(router_mod, "_ddgs_search", blocked)
    monkeypatch.setattr(router_mod, "_bing_search", ok)
    s = session_factory()
    router = SearchRouter(s, config={
        "engines": {"duckduckgo": {"enabled": True},
                    "bing": {"enabled": True}},
        "politeness": {"default_delay_s": 0, "jitter_s": 0,
                       "cache_ttl_minutes": 0},
        "routing": {"default": ["duckduckgo", "bing"]},
        "escalation": {"flaresolverr": {"enabled": False}},
    })
    results, stats = router.search("herbal tea wholesale")
    assert [r.url for r in results] == ["https://omega-bio.example/"]
    assert stats.used == ["duckduckgo", "bing"]     # blocked, then the next
    assert stats.fallbacks == 1
    s.close()


def test_every_engine_blocked_job_defers_then_resumes(session_factory,
                                                      site_server,
                                                      monkeypatch,
                                                      tmp_path):
    """Every route blocked -> the access layer raises Deferred -> the
    job re-queues with run_after and its deferrals counter up -> it
    RESUMES when the route works again and completes."""
    from buyerintel.access.types import Deferred

    state = {"defer_once": True}

    def flaky_fetch(self, url, **kw):
        if state["defer_once"]:
            raise Deferred(until=utcnow() + timedelta(minutes=30),
                           reason="every route blocked for the host")
        return _PROFILE_SOURCE(self, url, **kw)

    _wire(session_factory, monkeypatch, *site_server, tmp_path)
    monkeypatch.setattr(FetchLadder, "fetch", flaky_fetch)
    s = session_factory()
    expo, _year = _run_door_a(s, site_server[0])
    enqueue(s, "SOURCE_PROBE", entity_type="source",
            entity_id=expo.source_id, dedupe_key="e2e-defer-probe",
            priority=60)
    s.commit()
    stats = run_worker(session_factory, worker_id="e2e-defer", once=True,
                       poll_interval=0.01, beat_interval=3600,
                       recover_interval=3600)
    assert stats["deferred"] == 1
    item = s.scalars(select(WorkItem).where(
        WorkItem.job_type == "SOURCE_PROBE")).one()
    assert item.status == "queued"
    assert (item.deferrals or 0) == 1
    assert item.run_after is not None               # the earliest resume

    # time passes: the route works again - the job RESUMES and completes
    state["defer_once"] = False
    item.run_after = utcnow() - timedelta(seconds=1)
    s.commit()
    _drain(session_factory)
    s.refresh(item)
    assert item.status == "done"
    assert s.query(Company).count() >= 1            # the rows went through
    s.close()


def test_maps_plan_rows_through_intake(session_factory, site_server,
                                       monkeypatch, tmp_path):
    """A Maps plan producing rows through intake - fake MAPS_PLAN /
    MAPS_SEARCH handlers (registered and REMOVED; the real ones are
    M10.8.5); the queue wiring and the door-B intake are what's proven."""
    from buyerintel.intake.core import IntakeRow, intake_rows

    def fake_maps_plan(s, item):
        payload = item.payload or {}
        cells = [{"country": payload.get("country"),
                  "city": payload.get("city") or "Cairo",
                  "keyword": k}
                 for k in (payload.get("keywords") or ["herbs"])]
        return JobOutcome(
            result={"cells": len(cells)},
            next_jobs=[NextJob(
                job_type="MAPS_SEARCH", payload=c,
                dedupe_key=(f"maps:{c['country']}:{c['city']}:"
                            f"{c['keyword']}:0"), priority=40)
                for c in cells])

    def fake_maps_search(s, item):
        payload = item.payload or {}
        rows = [IntakeRow(name="Maps Spice Co",
                          website="https://maps-spice.example",
                          country=payload.get("country"))]
        intake_rows(s, rows, source="maps:google", door="B")
        return JobOutcome(result={"rows": 1})

    REGISTRY["MAPS_PLAN"] = fake_maps_plan
    REGISTRY["MAPS_SEARCH"] = fake_maps_search
    try:
        _wire(session_factory, monkeypatch, *site_server, tmp_path)
        s = session_factory()
        enqueue(s, "MAPS_PLAN", payload={"country": "EG", "city": "Cairo",
                                         "keywords": ["spice wholesaler"]},
                dedupe_key="e2e-maps", priority=40)
        s.commit()
        _drain(session_factory)
        company = _find(s, "maps spice")
        assert company is not None
        # the rows went through intake door B under the maps:google source
        record = s.scalars(select(SourceRecord).where(
            SourceRecord.source == "maps:google")).first()
        assert record is not None and record.company_id == company.id
        s.close()
    finally:
        REGISTRY.pop("MAPS_PLAN", None)
        REGISTRY.pop("MAPS_SEARCH", None)


def test_challenge_solved_cookies_reused_on_the_next_request(session):
    """A challenge solved by a fake solver; the solved session's cookies
    are stored (8.4) and the NEXT request (a fresh client - the
    production shape) carries them in the rung's context."""
    from buyerintel.access import memory as memory_mod
    from buyerintel.access.client import AccessClient, RungResponse
    from buyerintel.access.config import AccessConfig
    from buyerintel.access.types import Solution
    from buyerintel.db.models import FingerprintProfile, Proxy, SessionState

    OK_HTML = ("<html><body>" + "shop page content " * 50 + "</body></html>")
    CAPTCHA_URL = "https://www.google.com/sorry/search?q=x"
    SERP_URL = "https://www.google.com/search?q=y"

    @dataclass
    class Rung:
        """`mode='challenge'`: the challenge page until the token
        re-read (ctx.token set), which answers with the OK page whose
        final_url is OFF the /sorry path - detect() must not re-fire on
        the solved page. `mode='ok'`: the OK page always (the cookie
        reuse must be visible in the FIRST call's ctx)."""

        calls: list = field(default_factory=list)
        cookies: list = field(default_factory=list)
        mode: str = "challenge"

        def __call__(self, url, ctx):
            self.calls.append({"url": url, "ctx": ctx})
            if self.mode == "ok":
                return RungResponse(html=OK_HTML, status=200,
                                    final_url=url, cookies=[])
            if ctx.token is not None:
                return RungResponse(html=OK_HTML, status=200,
                                    final_url="https://www.google.com/search?q=x",
                                    cookies=list(self.cookies))
            return RungResponse(html="sorry", status=200,
                                final_url=url, cookies=[])

    def picker(url, host, **kw):
        return SimpleNamespace(id=1), {"id": 7, "user_agent": "UA/1"}

    def solver(s, challenge, *, now=None):
        return Solution(kind="token", value="TOK", provider="fake")

    session.add(Proxy(id=1, url_hash="h1", status="active"))
    session.add(FingerprintProfile(id=7, spec={"user_agent": "UA/1"}))
    session.commit()

    # the solved challenge's cookies arrive ON the ok page (8.4)
    rung = Rung(cookies=[{"name": "clearance", "value": "c"}])
    client = AccessClient(
        session, config=AccessConfig(pacing={}), rungs={1: rung},
        pick_context=picker, solver=solver)
    out = client.get(CAPTCHA_URL, purpose="serp")
    assert out.rung == 1
    assert out.attempts[0].outcome == "challenge_captcha"
    assert out.attempts[-1].outcome == "ok"
    row = session.query(SessionState).one()
    assert row.cookies == [{"name": "clearance", "value": "c"}]
    # the NEXT request (a fresh client - the production shape) reuses
    # them: the first call's ctx carries the stored cookies
    rung2 = Rung(mode="ok")
    client2 = AccessClient(
        session, config=AccessConfig(pacing={}), rungs={1: rung2},
        pick_context=picker, solver=solver)
    out2 = client2.get(SERP_URL, purpose="serp")
    assert out2.rung == 1
    assert rung2.calls[0]["ctx"].cookies == [
        {"name": "clearance", "value": "c"}]
    assert memory_mod  # imported for clarity: the 8.4 store, not a file


def test_the_breaker_opens(session, tmp_path):
    """Three unsolved challenges within the window -> the breaker opens
    -> Deferred; the open state is PERSISTED (M10.9.2) and a NEW client
    on the same file defers WITHOUT running a rung."""
    from buyerintel.access.client import AccessClient, RungResponse
    from buyerintel.access.config import AccessConfig, BreakerConfig
    from buyerintel.access.types import AccessError, Deferred, Unsolved
    from buyerintel.db.models import Proxy

    @dataclass
    class Rung:
        calls: list = field(default_factory=list)

        def __call__(self, url, ctx):
            self.calls.append(url)
            return RungResponse(html="sorry", status=200, final_url=url)

    def picker(url, host, **kw):
        return SimpleNamespace(id=1), {"id": 7, "user_agent": "UA/1"}

    def solver(s, challenge, *, now=None):
        return Unsolved("no solver in this test")

    session.add(Proxy(id=1, url_hash="h1", status="active"))
    session.commit()

    breaker_file = tmp_path / "breaker.json"
    cfg = AccessConfig(
        breaker=BreakerConfig(challenges=3, window_minutes=10,
                              breaker_minutes=60), pacing={})
    rung = Rung()
    client = AccessClient(session, config=cfg, rungs={1: rung},
                          pick_context=picker, solver=solver,
                          breaker_path=breaker_file)
    for _ in range(3):
        with pytest.raises((AccessError, Deferred)):   # unsolved per try
            client.get("https://www.google.com/sorry/search?q=x",
                       purpose="serp")
    with pytest.raises(Deferred) as exc:
        client.get("https://www.google.com/sorry/search?q=x",
                   purpose="serp")
    assert "breaker" in exc.value.reason
    assert breaker_file.is_file()                   # persisted (M10.9.2)

    rung2 = Rung()
    client2 = AccessClient(session, config=cfg, rungs={1: rung2},
                           pick_context=picker, solver=solver,
                           breaker_path=breaker_file)
    with pytest.raises(Deferred):
        client2.get("https://www.google.com/sorry/search?q=x",
                    purpose="serp")
    assert rung2.calls == []                        # no rung ran
