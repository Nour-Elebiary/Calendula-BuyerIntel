"""access/capture_all.py - the capture campaign (05_M10 section 17.3
+ 17.4, task M10.A.5): `buyerintel capture-all [--only ENGINE]
[--resume]` - M10.6 done by the machine.

The plan (config/capture_plan.yaml, generated on first run): for
every engine two product queries (from the ontology catalog -
config/products.yaml - in the seller persona's query style), one
region-specific query for the engines that have a region, one
nonsense query (the no-results page); for Maps the city Cairo plus
one more city and two keywords; for Google API and Brave API one
call each IF the keys exist.

The runner goes through the access layer AT NORMAL PACING (the v2
fetch - purpose/session_key/host_class route through AccessClient:
the pacing buckets, the breaker -> Deferred, the profiles), saves
each page under tests/fixtures/search/live/<engine>/ or
tests/fixtures/maps/ with its metadata, detects a challenge or
consent page met on the way and saves it as ITS OWN fixture
(M10.4.2's feed), appends to docs/M10_CAPTURE_LOG.md, is resumable
(data/capture_state.json - written after EVERY item), and finishes
with data/capture_report.md (engine | pages captured | challenge
kinds seen | parser tests present | status).

A4: the plan's URL formats are the REPO-documented ones only
(router._ddg_url for duckduckgo, capture.SERP_URLS for bing/naver/
yahoo_japan, the CSE endpoint for google_api, the brave API -
confirmed live 2026-12-03) plus the Maps search URL confirmed LIVE
2026-12-03 (https://www.google.com/maps/search/<query>+<city> ->
200 with a real page). Engines WITHOUT a repo-documented page URL
(brave HTML, yandex, baidu, google_html) are planned with url=null
and reported PENDING - never invented (A4; the adapters' URL work
is M10.7's, from these captures).

A3: the plan, the report and the log lines carry queries, hosts and
counts - never a key value.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
import subprocess
from pathlib import Path
from urllib.parse import quote

import yaml

from buyerintel.access.capture import _append_log
from buyerintel.access.challenge import detect
from buyerintel.access.types import Deferred
from buyerintel.config import PROJECT_ROOT, get_secret

log = logging.getLogger(__name__)

PLAN_PATH = PROJECT_ROOT / "config" / "capture_plan.yaml"
STATE_PATH = PROJECT_ROOT / "data" / "capture_state.json"
REPORT_PATH = PROJECT_ROOT / "data" / "capture_report.md"
SEARCH_DIR = PROJECT_ROOT / "tests" / "fixtures" / "search" / "live"
MAPS_DIR = PROJECT_ROOT / "tests" / "fixtures" / "maps"
CHALLENGE_DIR = PROJECT_ROOT / "tests" / "fixtures" / "challenges"
CAPTURE_LOG = PROJECT_ROOT / "docs" / "M10_CAPTURE_LOG.md"

# the repo-documented page-URL formats ONLY (A4 - no URL formats from
# memory; the engines missing here are planned with url=null)
_URL_TEMPLATES = {
    "duckduckgo": "https://duckduckgo.com/html/?q={query}",  # router._ddg_url
    "bing": "https://www.bing.com/search?q={query}&count=10",  # SERP_URLS
    "naver": "https://search.naver.com/search.naver?query={query}",
    "yahoo_japan": "https://search.yahoo.co.jp/search?p={query}",
}
MAPS_URL = "https://www.google.com/maps/search/{query}+{city}"  # live 12-03
CSE_URL = "https://www.googleapis.com/customsearch/v1"  # adapters/google.py
BRAVE_API_URL = ("https://api.search.brave.com/res/v1/web/search"
                 "?q={query}&count=10")                  # live 12-03 (A.2)

PLAN_ENGINES = ["duckduckgo", "brave", "bing", "yandex", "baidu",
                "naver", "yahoo_japan", "google_html"]
REGION_ENGINES = {"yandex": "Russia", "baidu": "China",
                  "naver": "South Korea", "yahoo_japan": "Japan"}
MAPS_CITIES = ["Cairo", "Istanbul"]
MAPS_KEYWORDS = ["herbal tea", "calendula flowers"]
NONSENSE_QUERY = "zxqjvq kwyqcmc"

REPORT_HEADER = ("engine | pages captured | challenge kinds seen "
                 "| parser tests present | status")

_LADDER = None      # the injectable ladder class (the tests monkeypatch)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40]


def build_item_url(engine: str, query: str, *, base: str | None = None,
                   city: str | None = None) -> str | None:
    """The item's URL from the repo-documented template; `base`
    rebuilds it onto a local fixture server (the tests; A7)."""
    if engine == "google_maps":
        url = MAPS_URL.format(query=quote(query), city=quote(city or ""))
    elif engine in _URL_TEMPLATES:
        url = _URL_TEMPLATES[engine].format(query=quote(query))
    else:
        return None
    if base:
        from urllib.parse import urlsplit, urlunsplit

        parts = urlsplit(url)
        base_parts = urlsplit(base)
        url = urlunsplit((base_parts.scheme, base_parts.netloc,
                          parts.path, parts.query, ""))
    return url


def _api_url(engine: str, query: str) -> str:
    if engine == "google_api":
        return f"{CSE_URL}?q={quote(query)}"   # the params ride the call
    if engine == "brave_api":
        return BRAVE_API_URL.format(query=quote(query))
    raise ValueError(f"engine {engine!r} is not an API engine")


def generate_plan(*, plan_path: Path | None = None, base: str | None = None,
                  get_key=None) -> dict:
    """The capture plan (generated on first run, 17.3). The two
    product queries come from the ontology catalog
    (config/products.yaml) in the seller persona's query style; the
    region query adds the engine's region; the nonsense query is the
    no-results page; the Maps items are the cities x keywords; the
    API items only when the keys exist."""
    from buyerintel.config import load_yaml

    plan_path = plan_path or PLAN_PATH
    get_key = get_key or get_secret
    products = load_yaml("products.yaml").get("products") or []
    two = products[:2]

    def product_query(p: dict, i: int) -> str:
        part = (p.get("part") or "").split()[0] if p.get("part") else ""
        if i == 0:
            return f"{p['name']} wholesale supplier"
        return f"{p['name']} {part} bulk".replace("  ", " ").strip()

    items: list[dict] = []
    for engine in PLAN_ENGINES:
        for i, product in enumerate(two):
            query = product_query(product, i)
            items.append({
                "id": f"{engine}:product{i + 1}:{_slug(query)}",
                "engine": engine, "surface": "product", "query": query,
                "url": build_item_url(engine, query, base=base)})
        if engine in REGION_ENGINES:
            region = REGION_ENGINES[engine]
            query = f"{two[0]['name']} importer {region}" if two else \
                f"wholesale importer {region}"
            items.append({
                "id": f"{engine}:region:{_slug(query)}",
                "engine": engine, "surface": "region", "query": query,
                "region": region,
                "url": build_item_url(engine, query, base=base)})
        items.append({
            "id": f"{engine}:noresults:{_slug(NONSENSE_QUERY)}",
            "engine": engine, "surface": "noresults",
            "query": NONSENSE_QUERY,
            "url": build_item_url(engine, NONSENSE_QUERY, base=base)})
    for city in MAPS_CITIES:
        for keyword in MAPS_KEYWORDS:
            query = f"{keyword} in {city}"
            items.append({
                "id": f"google_maps:maps:{_slug(query)}",
                "engine": "google_maps", "surface": "maps",
                "query": query, "city": city, "keyword": keyword,
                "url": build_item_url("google_maps", keyword, city=city,
                                      base=base)})
    if two and get_key("google_cse_api_key") and get_key("google_cse_id"):
        query = f"{two[0]['name']} wholesale supplier"
        items.append({
            "id": f"google_api:api:{_slug(query)}", "engine": "google_api",
            "surface": "api", "query": query, "url": _api_url(
                "google_api", query)})
    if two and get_key("brave_api_key"):
        query = f"{two[0]['name']} wholesale supplier"
        items.append({
            "id": f"brave_api:api:{_slug(query)}", "engine": "brave_api",
            "surface": "api", "query": query, "url": _api_url(
                "brave_api", query)})
    plan = {"generated_at": dt.datetime.now(dt.UTC).isoformat(),
            "items": items}
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    plan_path.write_bytes(
        yaml.safe_dump(plan, sort_keys=False).encode("utf-8"))
    log.info("capture plan generated: %d items -> %s", len(items),
             plan_path)
    return plan


def load_or_generate_plan(plan_path: Path | None = None, **kw) -> dict:
    plan_path = plan_path or PLAN_PATH
    if plan_path.is_file():
        return yaml.safe_load(plan_path.read_text(encoding="utf-8"))
    return generate_plan(plan_path=plan_path, **kw)


# ----------------------------------------------------------------- fetch

def make_fetch(session):
    """The real adapter: the v2 fetch through the access layer at
    normal pacing (10.1's arguments route through AccessClient - the
    pacing buckets, the breaker -> Deferred, the profiles)."""

    def fetch(url, *, purpose, session_key, host_class):
        from buyerintel.enrich.fetch import FetchLadder

        ladder_cls = _LADDER or FetchLadder
        ladder = ladder_cls(session)
        return ladder.fetch(url, purpose=purpose, session_key=session_key,
                            host_class=host_class)

    return fetch


def make_fetch_api(session):
    """The API engines' one call each, through the repo's adapters."""

    def fetch_api(engine: str, query: str) -> list[dict]:
        if engine == "google_api":
            from buyerintel.search.adapters.google import google_cse_search

            return google_cse_search(query, max_results=10, config={})
        from buyerintel.search.adapters.brave import brave_search

        return brave_search(query, max_results=10)

    return fetch_api


# ---------------------------------------------------------------- capture

def capture_item(session, item: dict, *, fetch, fetch_api=None,
                 search_dir: Path | None = None, maps_dir: Path | None = None,
                 challenge_dir: Path | None = None,
                 log_path: Path | None = None,
                 now: dt.datetime | None = None) -> dict:
    """One planned capture. Never raises for a blocked fetch (the
    block is the outcome); Deferred -> status 'deferred'. A challenge
    or consent page met on the way is saved as ITS OWN fixture."""
    now = now or dt.datetime.now(dt.UTC)
    search_dir = search_dir or SEARCH_DIR
    maps_dir = maps_dir or MAPS_DIR
    challenge_dir = challenge_dir or CHALLENGE_DIR
    log_path = log_path or CAPTURE_LOG
    row = {"id": item["id"], "engine": item["engine"],
           "surface": item["surface"], "query": item["query"],
           "url": item.get("url"), "status": None, "challenge": None,
           "files": {}}
    purpose = "serp" if item["surface"] != "maps" else "maps"
    host_class = ({"google_maps": "google_maps_action"}.get(
        item["engine"]) or item["engine"])
    session_key = f"capture:{item['engine']}"
    tool = "capture-all"

    if item["surface"] == "api":
        results = (fetch_api or make_fetch_api(session))(
            item["engine"], item["query"])
        out_dir = search_dir / item["engine"]
        out_dir.mkdir(parents=True, exist_ok=True)
        json_path = out_dir / f"{_slug(item['query'])}.json"
        json_path.write_bytes(json.dumps(results, indent=2).encode("utf-8"))
        row["status"] = "ok"
        row["files"] = {"json": str(json_path)}
        _append_log(log_path, {"captured_at": now.isoformat(),
                               "purpose": f"api:{item['engine']}",
                               "url": item["query"], "tool": tool,
                               "rung": "api", "proxy_id": None,
                               "outcome": "ok", "challenge": None,
                               "note": f"{len(results)} results"})
        return row

    if not item.get("url"):
        row["status"] = "skipped"
        row["detail"] = "no repo-documented page URL (A4) - pending M10.7"
        return row

    try:
        from buyerintel.enrich.fetch import BlockedError

        result = fetch(item["url"], purpose=purpose,
                       session_key=session_key, host_class=host_class)
    except Deferred as exc:
        row["status"] = "deferred"
        row["detail"] = (str(exc.reason) if hasattr(exc, "reason")
                         else "deferred")
        return row
    except BlockedError as exc:
        row["status"] = "blocked"
        row["detail"] = str(exc)[:200]
        return row

    out_dir = (maps_dir if item["surface"] == "maps"
               else search_dir) / item["engine"]
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / f"{_slug(item['query'])}.html"
    html_path.write_bytes(result.html.encode("utf-8"))
    row["status"] = "ok"
    row["files"] = {"html": str(html_path),
                    "metadata": str(out_dir
                                    / f"{_slug(item['query'])}.json")}
    attempts = list(getattr(result, "attempts", None) or [])
    browser_ran = any(getattr(a, "rung", 0) >= 4 for a in attempts)
    meta = {"url": item["url"], "query": item["query"],
            "engine": item["engine"], "surface": item["surface"],
            "purpose": purpose, "captured_at": now.isoformat(),
            "rung": getattr(result, "rung", None),
            "browser_rung_ran": browser_ran,
            "screenshot": None if not browser_ran else
            str(out_dir / f"{_slug(item['query'])}.png"),
            "status": row["status"], "challenge": None, "tool": tool}
    # a challenge or consent page met on the way: ITS OWN fixture (M10.4.2)
    challenge = detect(item["url"], status=getattr(result, "status", None),
                       html=result.html)
    if challenge is not None:
        kind_dir = challenge_dir / challenge.kind
        kind_dir.mkdir(parents=True, exist_ok=True)
        ch_path = kind_dir / f"{item['engine']}-{_slug(item['query'])}.html"
        ch_path.write_bytes(result.html.encode("utf-8"))
        row["challenge"] = challenge.kind
        row["files"]["challenge_fixture"] = str(ch_path)
        meta["challenge"] = challenge.kind
        meta["challenge_fixture"] = str(ch_path)
    (out_dir / f"{_slug(item['query'])}.json").write_text(
        json.dumps(meta, indent=2), encoding="utf-8")
    _append_log(log_path, {"captured_at": now.isoformat(),
                           "purpose": f"{item['surface']}:{item['engine']}",
                           "url": item["url"], "tool": tool,
                           "rung": getattr(result, "rung", None),
                           "proxy_id": None, "outcome": row["status"],
                           "challenge": row["challenge"],
                           "note": f"query={item['query']!r}"})
    return row


# ----------------------------------------------------------------- report

def _parser_test_present(engine: str) -> bool:
    tests_dir = PROJECT_ROOT / "tests"
    return any(engine in p.name for p in tests_dir.glob("test_*.py")) \
        if tests_dir.is_dir() else False


def write_report(rows: list[dict], report_path: Path,
                 *, engines_verify_ran: str | None = None) -> Path:
    """data/capture_report.md - the table of engine, pages captured,
    challenge kinds seen, parser tests present and status; the
    engines-verify note (it runs wherever a parser exists - the
    command is M10.9.1)."""
    by_engine: dict[str, list[dict]] = {}
    for row in rows:
        by_engine.setdefault(row["engine"], []).append(row)
    lines = ["# capture report",
             "",
             f"generated {dt.datetime.now(dt.UTC).isoformat()}",
             "",
             "| " + REPORT_HEADER + " |",
             "|" + "---|" * 5,
             ]
    for engine, engine_rows in sorted(by_engine.items()):
        ok = [r for r in engine_rows if r["status"] == "ok"]
        kinds = sorted({r["challenge"] for r in engine_rows
                        if r.get("challenge")})
        pending = all(r["status"] == "skipped" for r in engine_rows)
        status = ("pending" if pending
                  else "ok" if len(ok) == len(engine_rows) else "partial")
        tests = "yes" if _parser_test_present(engine) else "no"
        lines.append(f"| {engine} | {len(ok)} | "
                     f"{', '.join(kinds) or '-'} | {tests} | {status} |")
    lines.append("")
    if engines_verify_ran:
        lines.append(f"engines-verify --all: {engines_verify_ran}")
    else:
        lines.append("engines-verify --all: pending (the command is "
                     "M10.9.1; it runs wherever a parser exists)")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    return report_path


def _run_engines_verify() -> str:
    """engines-verify --all where a parser exists (17.3). The command
    is M10.9.1 - until then this is reported pending."""
    out = subprocess.run(
        ["uv", "run", "buyerintel", "engines-verify", "--all"],
        capture_output=True, text=True, timeout=600,
        cwd=str(PROJECT_ROOT))
    return (out.stdout or out.stderr or "").strip()[:500] or "ran"


# -------------------------------------------------------------------- run

def run_capture_all(*, only: str | None = None, resume: bool = False,
                    session=None, fetch=None, fetch_api=None,
                    plan: dict | None = None, plan_path: Path | None = None,
                    state_path: Path | None = None,
                    report_path: Path | None = None,
                    search_dir: Path | None = None,
                    maps_dir: Path | None = None,
                    challenge_dir: Path | None = None,
                    log_path: Path | None = None) -> dict:
    """The campaign. Resumable: the state file is written after EVERY
    item; --resume skips the finished captures (ok / challenge saved)
    without repeating them. Deferred rows continue the run."""
    state_path = state_path or STATE_PATH
    plan = plan if plan is not None else load_or_generate_plan(plan_path)
    state: dict = {}
    if resume and state_path.is_file():
        state = json.loads(state_path.read_text(encoding="utf-8"))
    if fetch is None:
        if session is None:
            from buyerintel.config import load_settings
            from buyerintel.db.engine import (
                get_engine,
                get_session,
                init_db,
            )

            settings = load_settings()
            init_db(get_engine(settings.db_url))
            session = get_session(settings.db_url)
        fetch = make_fetch(session)
    fetch_api = fetch_api or make_fetch_api(session)

    rows: list[dict] = []
    counts = {"captured": 0, "deferred": 0, "blocked": 0, "skipped": 0}
    for item in plan["items"]:
        if only and item["engine"] != only:
            continue
        if resume and state.get(item["id"], {}).get("status") in (
                "ok", "challenge"):
            continue
        row = capture_item(session, item, fetch=fetch, fetch_api=fetch_api,
                           search_dir=search_dir, maps_dir=maps_dir,
                           challenge_dir=challenge_dir, log_path=log_path)
        rows.append(row)
        state[item["id"]] = {"status": row["status"],
                             "files": row["files"]}
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_bytes(json.dumps(state, indent=2).encode("utf-8"))
        counts["captured" if row["status"] == "ok" else row["status"]] += 1
    engines_verify_ran = None
    if _engines_verify_available():
        engines_verify_ran = _run_engines_verify()
    report = write_report(rows, report_path or REPORT_PATH,
                          engines_verify_ran=engines_verify_ran)
    return {"rows": rows, "state": state, "report": str(report),
            **counts}


def _engines_verify_available() -> bool:
    """The command exists in the CLI? (M10.9.1 - until then: pending.)"""
    try:

        from buyerintel.cli import app

        return any(getattr(cmd, "name", "") == "engines-verify"
                   for cmd in app.registered_commands)
    except Exception:    # noqa: BLE001 - no CLI: pending
        return False
