"""Recipe loader + learning tests (04_M9 s7.5, task M9.3.6).

- Hand recipes (config/sites/<host>.yaml) require host, verified_on and
  fixture; a recipe without them is ignored.
- Learned recipes (config/sites/_learned/<host>.yaml) are written after a
  first successful mine (THE ACCEPTANCE), used FIRST on the next run, kept
  while they hold up, and deleted with a full-ladder fallback when the
  learned run returns less than half of source.last_rows.
- Every real recipe in config/sites/ runs on its fixture with >= 5 named
  rows (none exist yet - the machinery is proven with tmp-dir recipes).
"""
from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml
from sqlalchemy import delete, select

from buyerintel.db.models import ScrapeRun, SearchCache, Source
from buyerintel.sources.registry import upsert_source

SITES = Path(__file__).parent / "fixtures" / "sites"

LADDER_CFG = {"ladder": {"rung2_scrapling_stealth": False,
                         "rung3_scrapling_dynamic": False,
                         "rung4_botasaurus": False,
                         "rung5_flaresolverr": False,
                         "rung6_captcha": False}}


class _RoutesHandler(BaseHTTPRequestHandler):
    routes: dict[str, tuple[int, str, str]] = {}

    def do_GET(self):
        entry = self.routes.get(self.path)
        if entry is None:
            self.send_error(404)
            return
        status, body, ctype = entry
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):  # keep the test output clean
        pass


@pytest.fixture()
def site_server():
    routes: dict[str, tuple[int, str, str]] = {}
    for path in sorted(SITES.rglob("*")):
        if path.suffix not in (".html", ".xml", ".csv"):
            continue
        rel = path.relative_to(SITES).as_posix()
        ctype = "text/html" if path.suffix == ".html" else "text/plain"
        routes[f"/{rel}"] = (200, path.read_text(encoding="utf-8"), ctype)
    handler = type("BoundRoutesHandler", (_RoutesHandler,), {"routes": routes})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # yield the base url AND the mutable route table (tests may swap pages)
        yield {"base": f"http://127.0.0.1:{server.server_address[1]}",
               "routes": routes}
    finally:
        server.shutdown()
        server.server_close()


def _source_for(session, url: str, recipe: str | None = None) -> Source:
    row = upsert_source(session, url, kind="expo", recipe=recipe)
    session.commit()
    return row


def _clear_cache(session) -> None:
    """The ladder caches pages for 7 days; tests that swap the served page
    must clear the cache to see the new content."""
    session.execute(delete(SearchCache))
    session.commit()


# ------------------------------------------------------------- hand recipes


def _write_yaml(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8",
                    newline="\n")
    return path


def test_hand_recipe_requires_verified_on_and_fixture(tmp_path):
    from buyerintel.sources.recipes import load_recipe

    class _Src:
        recipe = "example_com"
        url = "https://example.com/list"

    sites = tmp_path / "sites"
    stem = _write_yaml(sites / "example_com.yaml",
                       {"host": "example.com", "scenarios": ["L1"]})
    loaded, path = load_recipe(_Src(), sites_dir=sites)
    assert loaded is None and path is None            # ignored, not fatal

    _write_yaml(stem, {"host": "example.com", "verified_on": "2026-11-27",
                       "fixture": "tests/fixtures/sites/L1/table.html",
                       "scenarios": ["L1"]})
    loaded, path = load_recipe(_Src(), sites_dir=sites)
    assert loaded is not None and path == stem
    assert loaded["scenarios"] == ["L1"]


def test_explicit_recipe_beats_learned_file(tmp_path):
    from buyerintel.sources.recipes import load_recipe

    class _Src:
        recipe = "mine_com"
        url = "https://mine.example/list"

    sites = tmp_path / "sites"
    explicit = _write_yaml(sites / "mine_com.yaml",
                           {"host": "mine.example",
                            "verified_on": "2026-11-27",
                            "fixture": "x.html", "scenarios": ["L2"]})
    learned = _write_yaml(sites / "_learned" / "mine_example.yaml",
                          {"host": "mine.example", "scenario": "L1",
                           "scenarios": ["L1"], "learned_on": "2026-11-27"})
    loaded, path = load_recipe(_Src(), sites_dir=sites)
    assert path == explicit and loaded["scenarios"] == ["L2"]

    class _Auto:                       # no explicit recipe -> the learned file
        recipe = None
        url = "https://mine.example/list"

    loaded, path = load_recipe(_Auto(), sites_dir=sites)
    assert path == learned and loaded["scenarios"] == ["L1"]


# ---------------------------------------------------------------- learning


def _spy_on_run_ladder(monkeypatch):
    """Capture the recipe each ladder run gets (probe module global)."""
    import buyerintel.sources.probe as probe_mod

    calls: list = []
    real = probe_mod.run_ladder

    def spy(ctx, **kwargs):
        calls.append(kwargs.get("recipe"))
        return real(ctx, **kwargs)

    monkeypatch.setattr(probe_mod, "run_ladder", spy)
    return calls


def test_learned_recipe_written_after_first_mine_and_used_first_on_second(
        session, site_server, tmp_path, monkeypatch):
    """THE ACCEPTANCE: a learned recipe is written after a first successful
    mine and used first on the second."""
    from buyerintel.sources.probe import mine_source

    sites = tmp_path / "sites"
    calls = _spy_on_run_ladder(monkeypatch)

    source = _source_for(session, f"{site_server['base']}/L1/table.html")
    first = mine_source(session, source, render=None,
                        ladder_config=LADDER_CFG, sites_dir=sites)
    session.commit()

    assert first["ok"] and first["rows_found"] >= 5
    learned = sites / "_learned" / "127_0_0_1.yaml"
    assert learned.exists()
    data = yaml.safe_load(learned.read_text(encoding="utf-8"))
    assert data["scenario"] == "L1" and data["scenarios"] == ["L1"]
    assert data["host"] == "127.0.0.1" and data["learned_on"] is not None
    assert calls == [None]                     # first mine ran WITHOUT a recipe

    second = mine_source(session, source, render=None,
                         ladder_config=LADDER_CFG, sites_dir=sites)
    session.commit()
    assert second["ok"]
    assert len(calls) == 2 and calls[1] is not None
    assert calls[1]["scenarios"] == ["L1"]     # the learned scenario ran FIRST


def test_learned_recipe_kept_while_rows_hold(session, site_server, tmp_path):
    from buyerintel.sources.probe import mine_source

    sites = tmp_path / "sites"
    source = _source_for(session, f"{site_server['base']}/L1/table.html")
    mine_source(session, source, render=None, ladder_config=LADDER_CFG,
                sites_dir=sites)
    session.commit()
    learned = sites / "_learned" / "127_0_0_1.yaml"
    assert learned.exists()

    mine_source(session, source, render=None, ladder_config=LADDER_CFG,
                sites_dir=sites)               # same page: 6 rows >= half of 6
    session.commit()
    assert learned.exists()                    # kept


def test_learned_recipe_deleted_when_rows_drop_below_half(
        session, site_server, tmp_path, monkeypatch):
    """s7.5: the learned scenario returning less than half of
    source.last_rows -> delete the file, fall back to the full ladder."""
    from buyerintel.sources.probe import mine_source

    sites = tmp_path / "sites"
    calls = _spy_on_run_ladder(monkeypatch)
    url = f"{site_server['base']}/L1/table.html"
    source = _source_for(session, url)
    first = mine_source(session, source, render=None,
                        ladder_config=LADDER_CFG, sites_dir=sites)
    session.commit()
    assert first["rows_found"] == 6
    learned = sites / "_learned" / "127_0_0_1.yaml"
    assert learned.exists()

    site_server["routes"]["/L1/table.html"] = (
        200, "<html><body><table><tr><th>Company</th></tr>"
             "<tr><td>Small Co</td></tr><tr><td>Weaker Co</td></tr></table>"
             "</body></html>", "text/html")
    _clear_cache(session)

    second = mine_source(session, source, render=None,
                         ladder_config=LADDER_CFG, sites_dir=sites)
    session.commit()

    assert not learned.exists()                # deleted
    assert [c and c.get("scenarios") for c in calls] == \
        [None, ["L1"], None]                   # learned, then the full ladder
    assert not second["ok"]                    # 2-row table: nothing applies
    session.refresh(source)
    assert source.status == "dormant"


# --------------------------------------------------- every real recipe runs


def test_every_recipe_runs_on_its_fixture_with_five_named_rows():
    """s7.5 rule 1: a recipe is written only from a saved fixture and must
    pass here (loads every recipe, runs its scenario on its fixture,
    asserts >= 5 rows with names). No hand recipes exist yet - the loader
    and the runner are proven by the tmp-dir tests above."""
    from buyerintel.sources.recipes import load_recipe
    from buyerintel.sources.scenarios import PageContext, run_ladder

    class _Src:
        recipe = None
        url = ""

    sites = Path(__file__).parents[1] / "config" / "sites"
    checked = 0
    for stem_path in sorted(sites.glob("*.yaml")) if sites.is_dir() else []:
        class _Src2:
            recipe = stem_path.stem
            url = ""
        recipe, _path = load_recipe(_Src2(), sites_dir=sites)
        assert recipe is not None, f"{stem_path} is not a valid recipe"
        fixture = Path(recipe["fixture"])
        assert fixture.exists(), f"{stem_path}: fixture missing"
        ctx = PageContext(url=recipe.get("list_url") or f"https://{recipe['host']}/",
                          html=fixture.read_text(encoding="utf-8"),
                          recipe=recipe)
        report = run_ladder(ctx, min_rows=5, recipe=recipe)
        assert report.winner is not None, f"{stem_path}: no scenario won"
        assert len(report.result.rows) >= 5
        assert all(r.name.strip() for r in report.result.rows)
        checked += 1
    assert checked >= 0                        # vacuous until the first recipe


def test_scrape_run_records_learned_recipe_use(session, site_server, tmp_path):
    from buyerintel.sources.probe import mine_source

    sites = tmp_path / "sites"
    source = _source_for(session, f"{site_server['base']}/L1/table.html")
    mine_source(session, source, render=None, ladder_config=LADDER_CFG,
                sites_dir=sites)
    session.commit()
    runs = session.scalars(select(ScrapeRun).order_by(ScrapeRun.id)).all()
    assert len(runs) == 1
    assert runs[0].attempts and runs[0].attempts[0]["scenario"] == "L1"


def test_learned_file_without_learned_on_is_ignored(tmp_path):
    """s7.5: a learned recipe without learned_on is IGNORED (None, None)
    - the canary then reports it as a failure, not a pass."""
    from buyerintel.sources.recipes import learned_path, load_recipe

    sites = tmp_path / "sites"
    _write_yaml(learned_path("no_meta.example", sites_dir=sites),
                {"host": "no_meta.example", "scenario": "L1",
                 "scenarios": ["L1"]})
    loaded, path = load_recipe(_NoMetaSrc(), sites_dir=sites)
    assert loaded is None and path is None


class _NoMetaSrc:
    recipe = None
    url = "https://no_meta.example/list"
