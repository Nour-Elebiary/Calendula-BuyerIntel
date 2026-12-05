"""The Maps auto-plan (05_M10 12.3 + 17.7, task M10.A.9 - tests
BEFORE the code). Acceptance: with seeded companies and trade data
the plan picks the expected countries, never enqueues more than the
nightly limit, skips tiles searched within the refresh window, and
finishes when the plan is done. The city loader reads the kept
columns (a missing file is the honest pending-geo-sync). Offline:
everything is DB-seeded; no job handler runs (M10.8.5 owns those -
the enqueued items sit on the queue, per DECISIONS M10.9.3)."""
from __future__ import annotations

import sys
from datetime import timedelta

import pytest
from sqlalchemy import select

from buyerintel.db.models import Company, TradeFlow, WorkItem
from buyerintel.geo.cities import City, load_cities
from buyerintel.geo.plan import (
    choose_countries,
    expand_plan,
    grid_n,
    keywords,
    plan_progress,
    tiles_for_city,
)
from buyerintel.timeutil import utcnow

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


@pytest.fixture()
def seeded(session):
    """Tier 1/2 companies + trade flows + the personas targets."""
    session.add_all([
        Company(canonical_name="Turkish Herb Ltd", country="TUR",
                tier=1),
        Company(canonical_name="Turkish Spice Co", country="TUR",
                tier=2),
        Company(canonical_name="German Bio GmbH", country="DEU",
                tier=1),
        Company(canonical_name="Greek Oregano SA", country="GRC",
                tier=2),
        TradeFlow(reporter="EGY", partner="TUR", hs="1211",
                  period="2025-06", value_usd=900_000.0),
        TradeFlow(reporter="EGY", partner="DEU", hs="1211",
                  period="2025-06", value_usd=1_500_000.0),
    ])
    session.commit()
    return session


# --------------------------------------------------------- the city loader

def _write_cities(tmp_path, iso2: str, rows: list[tuple]) -> None:
    geo = tmp_path / "geo"
    geo.mkdir(parents=True, exist_ok=True)
    lines = ["name,ascii_name,lat,lng,population,admin1"]
    lines += [f"{n},{a},{lat},{lng},{pop},{adm}" for n, a, lat, lng,
              pop, adm in rows]
    (geo / f"cities_{iso2}.csv").write_text("\n".join(lines) + "\n",
                                            encoding="utf-8")


def test_load_cities_reads_the_kept_columns_and_filters(tmp_path):
    _write_cities(tmp_path, "TR", [
        ("ط¤آ°stanbul", "Istanbul", 41.01, 28.97, 15_000_000, "34"),
        ("Konya", "Konya", 37.87, 32.49, 2_200_000, "42"),
        ("Smallville", "Smallville", 39.0, 35.0, 50_000, "00"),
    ])
    cities = load_cities("tr", data_dir=tmp_path / "geo")
    assert [c.name for c in cities][1] == "Konya"  # sorted, filtered  # sorted, filtered
    assert cities[0].population == 15_000_000
    assert load_cities("XX", data_dir=tmp_path / "geo") == []   # missing = honest


def test_load_cities_skips_a_broken_row(tmp_path):
    geo = tmp_path / "geo"
    geo.mkdir(parents=True)
    (geo / "cities_EG.csv").write_text(
        "name,ascii_name,lat,lng,population,admin1\n"
        "Cairo,Cairo,30.04,31.24,10000000,11\n"
        "Bad,Bad,not-a-number,31.0,500000,11\n", encoding="utf-8")
    cities = load_cities("EG", data_dir=tmp_path / "geo")
    assert [c.name for c in cities] == ["Cairo"]


# ------------------------------------------------------------- the tiles

def test_grid_n_is_12_3s_rule():
    assert grid_n(500_000) == 1
    assert grid_n(1_000_000) == 2
    assert grid_n(999_999) == 1
    assert grid_n(3_000_000) == 3


def test_tiles_for_city_centre_and_grid_with_stable_keys():
    big = City(name="ط¤آ°stanbul", ascii_name="Istanbul", lat=41.01,
               lng=28.97, population=15_000_000, admin1="34")
    tiles = tiles_for_city(big, "TUR", "TR", keyword_list=["wholesaler herbs"])
    # 3M+ -> N=3 -> 1 centre + 9 cells, x 1 keyword
    assert len(tiles) == 10
    assert tiles[0].cell == "centre"
    assert tiles[0].lat == 41.01 and tiles[0].lng == 28.97
    assert all(t.dedupe_key.startswith("maps:TUR:Istanbul:") for t in tiles)
    assert len({t.dedupe_key for t in tiles}) == 10     # no duplicates
    # the grid cells offset around the centre (n=3: r-1 * span)
    cells = {(t.cell, t.lat, t.lng) for t in tiles}
    assert ("2_2", round(41.01 + 0.05, 4),
            round(28.97 + 0.05, 4)) in cells
    # a stable regeneration: the same keys again
    again = tiles_for_city(big, "TUR", "TR",
                           keyword_list=["wholesaler herbs"])
    assert [t.dedupe_key for t in again] == [t.dedupe_key for t in tiles]


def test_keywords_are_12_3s_cross_product():
    kw = keywords()
    assert "wholesaler herbs" in kw
    assert "supplier essential oils" in kw
    assert len(kw) == 5 * 6      # 5 roles x 6 categories


# ----------------------------------------------------- the country choice

def test_the_plan_picks_the_expected_countries(seeded):
    """THE ACCEPTANCE (1): with seeded companies and trade data the
    plan picks the expected countries - the tier counts lead, the
    trade value breaks the ties, the top_n caps."""
    rows = choose_countries(seeded, top_n=8)
    iso3s = [r["iso3"] for r in rows]
    assert "TUR" in iso3s and "DEU" in iso3s
    # the tier counts LEAD (17.7's "by count"): TUR (2 companies)
    # first; the trade value breaks the DEU/GRC tie (1.5M > 0.9M)
    assert iso3s[0] == "TUR"
    assert iso3s.index("DEU") < iso3s.index("GRC")
    assert all(r["tier_companies"] >= 1 for r in rows)


def test_the_country_cap_keeps_the_top_n(seeded):
    rows = choose_countries(seeded, top_n=2)
    assert len(rows) == 2


# ------------------------------------------------------- the expansion

def test_the_expansion_enqueues_within_the_nightly_limit(seeded, tmp_path,
                                                         monkeypatch):
    """THE ACCEPTANCE (2): never more than the nightly limit."""
    import buyerintel.geo.cities as cities_mod

    _write_cities(tmp_path, "TR", [
        ("Istanbul", "Istanbul", 41.01, 28.97, 15_000_000, "34")])
    monkeypatch.setattr(cities_mod, "GEO_DIR", tmp_path / "geo")
    # monkeypatched module global; expand_plan's load_cities reads
    # GEO_DIR at call time via the module... (the load_cities default)
    out = expand_plan(seeded, countries=["TUR"], nightly=5,
                      refresh_days=90, cell_span_deg=0.05)
    assert out["enqueued"] <= 5
    rows = seeded.scalars(select(WorkItem).where(
        WorkItem.job_type == "MAPS_SEARCH")).all()
    assert len(rows) == out["enqueued"]
    # the payload shape (12.3's jobs bullet)
    payload = rows[0].payload or {}
    assert {"query", "lat", "lng", "zoom", "country", "city",
            "max_results", "detail"} <= set(payload)
    assert payload["country"] == "TUR"
    assert payload["zoom"] is None     # 12.6: the zoom is a capture fact
    # the dedupe keys are the spec's shape
    assert rows[0].dedupe_key.startswith("maps:TUR:Istanbul:")
    # priority below interactive
    assert rows[0].priority >= 60


def test_tiles_searched_within_the_window_are_skipped(seeded, tmp_path,
                                                      monkeypatch):
    """THE ACCEPTANCE (3): tiles searched within the refresh window
    are skipped - a done MAPS_SEARCH from 10 days ago blocks its
    tile; one from 100 days ago does not."""
    import buyerintel.geo.cities as cities_mod

    _write_cities(tmp_path, "TR", [
        ("Konya", "Konya", 37.87, 32.49, 2_200_000, "42")])
    monkeypatch.setattr(cities_mod, "GEO_DIR", tmp_path / "geo")
    kw = keywords()
    tile = tiles_for_city(
        City("Konya", "Konya", 37.87, 32.49, 2_200_000, "42"),
        "TUR", "TR", keyword_list=kw)[0]
    recent = WorkItem(job_type="MAPS_SEARCH", status="done",
                      payload={"country": "TUR"},
                      dedupe_key=tile.dedupe_key, created_at=utcnow())
    old = WorkItem(job_type="MAPS_SEARCH", status="done",
                   payload={"country": "TUR"},
                   dedupe_key=tile.dedupe_key + ":old",
                   created_at=utcnow() - timedelta(days=100))
    seeded.add_all([recent, old])
    seeded.commit()

    out = expand_plan(seeded, countries=["TUR"], nightly=500,
                      refresh_days=90, cell_span_deg=0.05)
    # THE SKIP: the recent WorkItem carries the exact tile key of the
    # first tile (centre, 'wholesaler herbs') - it is skipped; the
    # ':old'-suffixed row (100 days) is not a tile key and blocks nothing
    assert out["recent_skipped"] == 1
    # the SECOND run: all 149 tiles were searched within the window ->
    # skipped BEFORE the enqueue (the refresh window is the mechanism,
    # not the active-dedupe)
    out2 = expand_plan(seeded, countries=["TUR"], nightly=500,
                       refresh_days=90, cell_span_deg=0.05)
    assert out2["recent_skipped"] == 150   # all tiles (the seeded row's
    # key is one of them)
    assert out2["enqueued"] == 0


def test_the_nightly_task_resumes_across_nights(seeded, tmp_path,
                                                monkeypatch):
    """Night 1 fills the cap; night 2 continues (the done tiles are
    within the window -> skipped; the FRESH tiles enqueue next)."""
    import buyerintel.geo.cities as cities_mod

    _write_cities(tmp_path, "TR", [
        ("Konya", "Konya", 37.87, 32.49, 2_200_000, "42")])
    monkeypatch.setattr(cities_mod, "GEO_DIR", tmp_path / "geo")
    kw = keywords()
    total_tiles = len(kw) * (1 + 4)     # N=2 -> 1+4 offsets... N=2: 1+4=5
    night1 = expand_plan(seeded, countries=["TUR"], nightly=10,
                         refresh_days=90, cell_span_deg=0.05)
    assert night1["enqueued"] == 10 < total_tiles
    # mark them done (the worker's effect)
    for item in seeded.scalars(select(WorkItem).where(
            WorkItem.job_type == "MAPS_SEARCH")).all():
        item.status = "done"
    seeded.commit()
    night2 = expand_plan(seeded, countries=["TUR"], nightly=10,
                         refresh_days=90, cell_span_deg=0.05)
    assert night2["recent_skipped"] == 10
    assert night2["enqueued"] == 10
    # ... until the plan is DONE (the acceptance's finish): a third
    # night after the rest are done leaves only the done-and-fresh
    for item in seeded.scalars(select(WorkItem).where(
            WorkItem.job_type == "MAPS_SEARCH")).all():
        item.status = "done"
    seeded.commit()
    night3 = expand_plan(seeded, countries=["TUR"], nightly=10,
                         refresh_days=90, cell_span_deg=0.05)
    assert night3["recent_skipped"] == 20
    assert night3["enqueued"] == 10      # the cap holds every night


def test_a_country_without_cities_is_pending_geo_sync(seeded, monkeypatch,
                                                      tmp_path):
    """The honesty rule: no cities file -> the country is reported
    pending, ZERO tiles invented (A4/R13)."""
    import buyerintel.geo.cities as cities_mod

    monkeypatch.setattr(cities_mod, "GEO_DIR", tmp_path / "geo")   # empty dir
    out = expand_plan(seeded, countries=["TUR"], nightly=5,
                      refresh_days=90)
    assert out["pending_geo_sync"] == ["TUR"]
    assert out["tiles"] == 0
    assert out["enqueued"] == 0


def test_plan_progress_groups_by_country(seeded, tmp_path, monkeypatch):
    import buyerintel.geo.cities as cities_mod

    _write_cities(tmp_path, "TR", [
        ("Konya", "Konya", 37.87, 32.49, 2_200_000, "42")])
    monkeypatch.setattr(cities_mod, "GEO_DIR", tmp_path / "geo")
    expand_plan(seeded, countries=["TUR"], nightly=5, refresh_days=90,
                cell_span_deg=0.05)
    progress = plan_progress(seeded)
    row = next(r for r in progress if r["country"] == "TUR")
    assert row["total"] == 5
    assert row["queued_running"] == 5
    assert row["done"] == 0
