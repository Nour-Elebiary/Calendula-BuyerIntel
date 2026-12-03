"""CAPTURE-ALL tests (05_M10 section 17.3 + 17.4, task M10.A.5 -
tests BEFORE the code, in access/capture_all.py + cli capture-all).

The acceptance: with fake adapters and a LOCAL FIXTURE SERVER the
command captures every planned page, writes the log lines and the
report, resumes after an interruption without repeating finished
captures, and a challenge page met on the way is saved as its own
fixture.

The plan (config/capture_plan.yaml, generated on first run): for
every engine two product queries (from the ontology catalog), one
region-specific query for the engines that have a region, one
nonsense query (the no-results page); for Maps the city Cairo plus
one more city and two keywords; for Google API and Brave API one
call each IF the keys exist. The runner goes through the access
layer (the v2 fetch - pacing, breaker -> Deferred), saves each page
under tests/fixtures/search/live/ or tests/fixtures/maps/ with its
metadata, appends to docs/M10_CAPTURE_LOG.md, and finishes with
data/capture_report.md (engine | pages | challenge kinds | parser
tests | status).

A4: the plan's URL formats are the REPO-documented ones only
(router._ddg_url, capture.SERP_URLS, the CSE endpoint, the brave
API - confirmed live 2026-12-03 in M10.A.2's row) plus the Maps
search URL confirmed LIVE 2026-12-03 (200 with a real page);
engines WITHOUT a repo-documented page URL are planned with
url=null and reported pending (never invented - A4). A7: no test
touches the real web - the fixture server is 127.0.0.1 and the
URLs are rebuilt onto it.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from buyerintel.access.capture_all import (
    REPORT_HEADER,
    build_item_url,
    capture_item,
    generate_plan,
    load_or_generate_plan,
    run_capture_all,
)
from buyerintel.access.types import Deferred
from buyerintel.enrich.fetch import BlockedError, FetchResult

PRODUCT_HTML = ("<html><body><h1>results</h1>"
                "<a href='/x'>one</a><a href='/y'>two</a></body></html>")
CHALLENGE_HTML = ("<html><body>unusual traffic</body>"
                  "<div class=g-recaptcha data-sitekey=SK1></div></html>")
MAPS_HTML = "<html><body role=feed><div class=card>place</div></body></html>"

RESULT_JSON = json.dumps(
    [{"title": "herb co", "url": "https://herb.example/"}])


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server API
        if "challenge" in self.path:
            body, code = CHALLENGE_HTML.encode(), 200
        elif "maps" in self.path:
            body, code = MAPS_HTML.encode(), 200
        elif "zxqjvq" in self.path:
            body, code = b"<html><body>no results</body></html>", 200
        else:
            body, code = PRODUCT_HTML.encode(), 200
        self.send_response(code)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture()
def fixture_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _local_fetch(fixture_server):
    """The fake adapter: the REAL fetch through the local fixture
    server (the URLs were rebuilt onto it by the plan's base)."""
    def fetch(url, *, purpose, session_key, host_class):
        resp = httpx.get(url, timeout=5.0)
        return FetchResult(url=url, html=resp.text, rung=1, status=200)
    return fetch


# ---------------------------------------------------------------- plan

def test_plan_generated_on_first_run(tmp_path, monkeypatch):
    plan_path = tmp_path / "capture_plan.yaml"
    monkeypatch.setattr(
        "buyerintel.access.capture_all.get_secret", lambda name: None)
    plan = generate_plan(plan_path=plan_path)
    assert plan_path.is_file()
    items = plan["items"]
    engines = {i["engine"] for i in items}
    # every planned engine is present
    assert {"duckduckgo", "brave", "bing", "yandex", "baidu", "naver",
            "yahoo_japan", "google_html"} <= engines
    # two product queries per engine + one no-results
    for engine in ("duckduckgo", "bing"):
        surfaces = [i["surface"] for i in items if i["engine"] == engine]
        assert surfaces.count("product") == 2
        assert surfaces.count("noresults") == 1
    # one region-specific query for the engines that have a region
    yandex = [i for i in items if i["engine"] == "yandex"]
    region_items = [i for i in yandex if i["surface"] == "region"]
    assert len(region_items) == 1
    assert region_items[0].get("region") == "Russia"
    # Maps: the city Cairo plus one more city, two keywords
    maps = [i for i in items if i["surface"] == "maps"]
    cities = {i["city"] for i in maps}
    assert cities == {"Cairo", "Istanbul"}
    assert len({i["keyword"] for i in maps}) == 2
    # no API items without keys
    assert not [i for i in items if i["surface"] == "api"]
    # the nonsense query exists (the no-results page)
    assert any("zxqjvq" in i["query"] for i in items)


def test_plan_api_items_only_when_keys_exist(tmp_path, monkeypatch):
    plan_path = tmp_path / "capture_plan.yaml"

    def key(name):
        return "K" if name in ("google_cse_api_key", "google_cse_id",
                               "brave_api_key") else None

    monkeypatch.setattr(
        "buyerintel.access.capture_all.get_secret", key)
    plan = generate_plan(plan_path=plan_path)
    api = [i for i in plan["items"] if i["surface"] == "api"]
    assert {i["engine"] for i in api} == {"google_api", "brave_api"}
    assert all(i["url"] for i in api)


def test_engines_without_a_url_template_are_planned_honestly(tmp_path,
                                                             monkeypatch):
    """A4: no URL formats from memory - brave (HTML), yandex, baidu,
    google_html have NO repo-documented page URL; their items carry
    url=None and the runner reports them pending."""
    monkeypatch.setattr(
        "buyerintel.access.capture_all.get_secret", lambda name: None)
    plan = generate_plan(plan_path=tmp_path / "p.yaml")
    brave = [i for i in plan["items"] if i["engine"] == "brave"]
    assert all(i["url"] is None for i in brave)
    bing = [i for i in plan["items"] if i["engine"] == "bing"]
    assert all(i["url"] for i in bing)       # repo-documented template
    duck = [i for i in plan["items"] if i["engine"] == "duckduckgo"]
    assert all(i["url"] for i in duck)       # router._ddg_url


def test_load_or_generate_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "buyerintel.access.capture_all.get_secret", lambda name: None)
    plan_path = tmp_path / "capture_plan.yaml"
    first = load_or_generate_plan(plan_path=plan_path)
    second = load_or_generate_plan(plan_path=plan_path)
    assert first["items"] == second["items"]


def test_build_item_url_rebuilds_onto_the_base(fixture_server):
    url = build_item_url("bing", "calendula flowers",
                         base=fixture_server)
    assert url.startswith(fixture_server)
    assert "calendula+flowers" in url.replace("%20", "+")


# --------------------------------------------------------------- the run

def _run(tmp_path, fetch, **kw):
    return run_capture_all(
        fetch=fetch, plan_path=tmp_path / "plan.yaml",
        state_path=tmp_path / "state.json",
        report_path=tmp_path / "report.md",
        search_dir=tmp_path / "fixtures" / "search",
        maps_dir=tmp_path / "fixtures" / "maps",
        challenge_dir=tmp_path / "fixtures" / "challenges",
        log_path=tmp_path / "capture_log.md",
        **kw)


def test_run_captures_every_planned_page(tmp_path, monkeypatch,
                                         fixture_server):
    monkeypatch.setattr(
        "buyerintel.access.capture_all.get_secret", lambda name: None)
    plan = generate_plan(plan_path=tmp_path / "plan.yaml",
                         base=fixture_server)
    out = _run(tmp_path, _local_fetch(fixture_server), plan=plan)
    assert out["captured"] > 0
    # every planned item with a URL produced its fixture + metadata
    for row in out["rows"]:
        if row["status"] == "ok":
            assert row["files"]["html"]
            assert row["files"]["metadata"]
    # the log lines were written (one per processed item)
    log_text = (tmp_path / "capture_log.md").read_text(encoding="utf-8")
    assert log_text.count("| capture-all |") >= out["captured"]
    # the report exists with the table
    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert REPORT_HEADER.split("|")[1].strip() in report
    assert "duckduckgo" in report and "bing" in report


def test_run_reports_the_table_and_the_engines_verify_note(
        tmp_path, monkeypatch, fixture_server):
    monkeypatch.setattr(
        "buyerintel.access.capture_all.get_secret", lambda name: None)
    plan = generate_plan(plan_path=tmp_path / "plan.yaml",
                         base=fixture_server)
    _run(tmp_path, _local_fetch(fixture_server), plan=plan)
    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    for header in ("pages", "challenge kinds", "parser tests",
                   "status"):
        assert header in report
    assert "engines-verify" in report       # the note (M10.9.1 pending)
    # the engine rows: pages captured > 0 for the URL-bearing engines
    assert "duckduckgo" in report


def test_resume_skips_finished_captures(tmp_path, monkeypatch,
                                        fixture_server):
    monkeypatch.setattr(
        "buyerintel.access.capture_all.get_secret", lambda name: None)
    plan = generate_plan(plan_path=tmp_path / "plan.yaml",
                         base=fixture_server)
    calls = []
    fetch = _local_fetch(fixture_server)

    def counting_fetch(url, **kw):
        calls.append(url)
        return fetch(url, **kw)

    first = _run(tmp_path, counting_fetch, plan=plan)
    n_first = len(calls)
    assert n_first > 0
    second = _run(tmp_path, counting_fetch, plan=plan, resume=True)
    assert len(calls) == n_first            # NOTHING repeated
    assert second["captured"] == 0
    # an unfinished item (its state entry removed) is the ONLY one redone
    (tmp_path / "state.json").write_text(json.dumps(
        {k: v for k, v in first["state"].items()
         if k != first["rows"][0]["id"]}))
    third = _run(tmp_path, counting_fetch, plan=plan, resume=True)
    assert len(calls) == n_first + 1        # exactly the one item redone
    assert third["captured"] == 1


def test_challenge_page_saved_as_its_own_fixture(tmp_path, monkeypatch,
                                                 fixture_server):
    monkeypatch.setattr(
        "buyerintel.access.capture_all.get_secret", lambda name: None)
    plan = generate_plan(plan_path=tmp_path / "plan.yaml",
                         base=fixture_server)
    # force one item's URL onto the challenge page
    item = plan["items"][0]
    item["url"] = fixture_server + "/challenge?q=" + item["query"]
    out = _run(tmp_path, _local_fetch(fixture_server), plan=plan)
    row = out["rows"][0]
    assert row["challenge"]                 # the kind was detected
    assert row["files"]["challenge_fixture"]
    from pathlib import Path

    assert Path(row["files"]["challenge_fixture"]).is_file()
    log_text = (tmp_path / "capture_log.md").read_text(encoding="utf-8")
    assert row["challenge"] in log_text


def test_deferred_on_quota_or_breaker_continues_the_run(tmp_path,
                                                        monkeypatch,
                                                        fixture_server):
    monkeypatch.setattr(
        "buyerintel.access.capture_all.get_secret", lambda name: None)
    plan = generate_plan(plan_path=tmp_path / "plan.yaml",
                         base=fixture_server)
    deferred_ids = {plan["items"][0]["id"]}

    def fetch(url, *, purpose, session_key, host_class):
        if any(url == i["url"] for i in plan["items"]
               if i["id"] in deferred_ids):
            raise Deferred(until=None, reason="breaker open for test")
        return FetchResult(url=url, html=PRODUCT_HTML, rung=1, status=200)

    out = _run(tmp_path, fetch, plan=plan)
    statuses = {r["id"]: r["status"] for r in out["rows"]}
    assert statuses[plan["items"][0]["id"]] == "deferred"
    assert any(s == "ok" for s in statuses.values())   # the run continued


def test_blocked_fetch_is_the_outcome_not_a_crash(tmp_path, monkeypatch,
                                                  fixture_server):
    monkeypatch.setattr(
        "buyerintel.access.capture_all.get_secret", lambda name: None)
    plan = generate_plan(plan_path=tmp_path / "plan.yaml",
                         base=fixture_server)

    def fetch(url, *, purpose, session_key, host_class):
        raise BlockedError(2, "blocked: 403 for test")

    out = _run(tmp_path, fetch, plan=plan)
    # the url-less engines are skipped BEFORE the fetch (A4); every
    # fetch that ran reports the block as ITS outcome
    assert any(r["status"] == "blocked" for r in out["rows"])
    assert all(r["status"] == "blocked" for r in out["rows"]
               if r["status"] != "skipped")


def test_only_engine_filter(tmp_path, monkeypatch, fixture_server):
    monkeypatch.setattr(
        "buyerintel.access.capture_all.get_secret", lambda name: None)
    plan = generate_plan(plan_path=tmp_path / "plan.yaml",
                         base=fixture_server)
    out = _run(tmp_path, _local_fetch(fixture_server), plan=plan,
               only="bing")
    assert out["rows"]
    assert {r["engine"] for r in out["rows"]} == {"bing"}


def test_the_default_fetch_goes_through_the_v2_ladder(tmp_path,
                                                      monkeypatch):
    """The runner's default goes through FetchLadder.fetch with the
    10.1 arguments (purpose/session_key/host_class) - the access
    layer's pacing and breaker apply."""
    import buyerintel.access.capture_all as ca

    seen = {}

    class FakeLadder:
        def __init__(self, session, config=None):
            seen["session"] = session

        def fetch(self, url, **kw):
            seen["kw"] = kw
            return FetchResult(url=url, html="x", rung=1, status=200)

    monkeypatch.setattr(ca, "_LADDER", FakeLadder)
    fetch = ca.make_fetch(session="S")
    item = {"engine": "bing", "surface": "product",
            "query": "calendula", "id": "x",
            "url": "https://www.bing.com/search?q=calendula"}
    row = capture_item(session="S", item=item, fetch=fetch,
                       search_dir=tmp_path / "s", maps_dir=tmp_path / "m",
                       challenge_dir=tmp_path / "c",
                       log_path=tmp_path / "log.md")
    assert seen["kw"]["purpose"] == "serp"
    assert seen["kw"]["session_key"].startswith("capture:")
    assert seen["kw"]["host_class"] == "bing"
    assert row["status"] == "ok"


def test_api_items_are_captured_through_the_adapter(tmp_path,
                                                    monkeypatch):
    monkeypatch.setattr(
        "buyerintel.access.capture_all.get_secret", lambda name: None)
    item = {"id": "google_api:api:x", "engine": "google_api",
            "surface": "api", "query": "calendula",
            "url": "https://www.googleapis.com/customsearch/v1"}
    calls = []

    def fetch_api(engine, query):
        calls.append((engine, query))
        return [{"title": "herb co", "url": "https://herb.example/"}]

    out = run_capture_all(
        fetch=lambda *a, **k: pytest.fail("no html fetch for api items"),
        fetch_api=fetch_api, plan={"items": [item]},
        plan_path=tmp_path / "p", state_path=tmp_path / "s.json",
        report_path=tmp_path / "r.md", search_dir=tmp_path / "fs",
        maps_dir=tmp_path / "fm", challenge_dir=tmp_path / "fc",
        log_path=tmp_path / "l.md")
    assert calls == [("google_api", "calendula")]
    row = out["rows"][0]
    assert row["status"] == "ok"
    assert row["files"]["json"]            # the API result saved as JSON


# ---------------------------------------------------------------- the CLI

def test_cli_capture_all_prints_the_summary(monkeypatch, tmp_path):
    from typer.testing import CliRunner

    import buyerintel.access.capture_all as ca
    from buyerintel.cli import app

    monkeypatch.setattr(
        ca, "run_capture_all",
        lambda **kw: {"captured": 3, "deferred": 1, "blocked": 0,
                      "skipped": 0, "rows": [],
                      "report": str(tmp_path / "r.md")})
    result = CliRunner().invoke(app, ["capture-all", "--only", "bing"])
    assert result.exit_code == 0, result.output
    assert "3" in result.output and "report" in result.output.lower()
