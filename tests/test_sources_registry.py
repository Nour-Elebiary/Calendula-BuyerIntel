"""Sources registry tests (04_M9 s7.2 methods 1+5, s4.3, task M9.3.4).

- `upsert_source`: URL normalization (tracking params, fragment, case),
  the unique-URL upsert (acceptance: same URL twice with a tracking query
  and different case -> one row) and the fill-empty-fields-only update.
- Migration `0005_seed_sources`: one `expo` row per config/expo_maps stem
  (excluding `_generic`), status='unknown', no URL; idempotent.
- CLI `sources-add`, `sources-list`, `sources-seed`.
"""
from __future__ import annotations

from sqlalchemy import func, select

from buyerintel.db.models import Expo, Source
from buyerintel.sources.registry import normalize_source_url, upsert_source

# ------------------------------------------------------------- normalize_url


def test_normalize_url_strips_tracking_fragment_and_case():
    assert normalize_source_url(
        "https://Example.com/List/?utm_source=nl&fbclid=abc&page=2#top"
    ) == "https://example.com/List/?page=2"


def test_normalize_url_keeps_clean_query_verbatim():
    assert normalize_source_url("https://example.com/list?page=3&lang=de") == (
        "https://example.com/list?page=3&lang=de")


def test_normalize_url_all_tracking_drops_query():
    assert normalize_source_url("https://example.com/l?utm_term=x&gclid=1") == (
        "https://example.com/l")


def test_normalize_url_bare_domain_gets_https():
    assert normalize_source_url("Example.com/exhibitors") == (
        "https://example.com/exhibitors")


# ------------------------------------------------------------- upsert_source


def test_same_url_twice_creates_one_row(session):
    """THE ACCEPTANCE: tracking query + different case -> one row."""
    a = upsert_source(session, "https://Example.com/exhibitors?utm_campaign=x")
    b = upsert_source(session, "https://example.com/EXHIBITORS?utm_campaign=y")
    session.flush()
    assert a.id == b.id
    assert session.scalar(select(func.count()).select_from(Source)) == 1


def test_upsert_defaults(session):
    row = upsert_source(session, "https://example.com/directory")
    assert row.status == "new"
    assert row.discovered_via == "manual"
    assert row.host == "example.com"
    assert row.discovered_at is not None


def test_upsert_fills_empty_fields_keeps_first_discovery(session):
    first = upsert_source(session, "https://example.com/members",
                          discovered_via="link")
    second = upsert_source(session, "https://example.com/members",
                           kind="association", name="Assoc", country="Germany",
                           discovered_via="manual")
    assert second.id == first.id
    assert second.kind == "association"          # empty field filled
    assert second.name == "Assoc"
    assert second.country == "Germany"
    assert second.discovered_via == "link"       # first writer wins


# ------------------------------------------------- migration 0005_seed_sources


def test_seed_sources_migration_creates_expo_rows(tmp_path):
    """One expo row per config/expo_maps stem (excluding _generic),
    status='unknown', no URL - named so ingest_expo reuses the row."""
    from sqlalchemy.orm import sessionmaker

    from buyerintel.db.engine import make_engine, upgrade_head
    from buyerintel.discover import known_expos

    url = f"sqlite:///{tmp_path / 'seed.db'}"
    assert upgrade_head(url) == "0006_access_tables"   # the chain now ends at 0006
    s = sessionmaker(bind=make_engine(url))()
    rows = s.scalars(select(Expo)).all()
    expected = set(known_expos().values())       # yaml expo names per stem
    assert {r.name for r in rows} == expected
    assert all(r.status == "unknown" and r.website is None for r in rows)
    # executing once (upgrade again) is a no-op
    upgrade_head(url)
    assert s.scalar(select(func.count()).select_from(Expo)) == len(expected)
    s.close()


# --------------------------------------------------------------------- CLI


def _runner(tmp_path, monkeypatch):
    monkeypatch.setenv("BUYERINTEL_DB_URL", f"sqlite:///{tmp_path / 'cli.db'}")
    import buyerintel.db.engine as db_engine

    monkeypatch.setattr(db_engine, "_engine", None)
    monkeypatch.setattr(db_engine, "_session_factory", None)
    from typer.testing import CliRunner

    return CliRunner()


def test_cli_sources_add_same_url_twice_one_row(tmp_path, monkeypatch):
    runner = _runner(tmp_path, monkeypatch)
    from buyerintel.cli import app

    r = runner.invoke(app, ["sources-add",
                            "https://Example.com/exhibitors?utm_source=x"])
    assert r.exit_code == 0, r.output
    assert "created" in r.output
    r = runner.invoke(app, ["sources-add",
                            "https://example.com/EXHIBITORS?utm_source=y"])
    assert r.exit_code == 0, r.output
    assert "updated" in r.output                 # existing row, not a second

    r = runner.invoke(app, ["sources-list"])
    assert r.exit_code == 0, r.output
    assert r.output.count("example.com/exhibitors") == 1
    assert "manual" in r.output


def test_cli_sources_add_rejects_bad_kind(tmp_path, monkeypatch):
    runner = _runner(tmp_path, monkeypatch)
    from buyerintel.cli import app

    r = runner.invoke(app, ["sources-add", "https://example.com/",
                            "--kind", "nonsense"])
    assert r.exit_code != 0


def test_cli_sources_seed(tmp_path, monkeypatch):
    runner = _runner(tmp_path, monkeypatch)
    from buyerintel.cli import app

    r = runner.invoke(app, ["sources-seed"])
    assert r.exit_code == 0, r.output
    assert "0006_access_tables" in r.output
    # second run: still at head, still no duplicates
    r = runner.invoke(app, ["sources-seed"])
    assert r.exit_code == 0, r.output
    assert "0006_access_tables" in r.output
