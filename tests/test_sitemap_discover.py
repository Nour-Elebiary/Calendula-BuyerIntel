"""The sitemap URL-discovery kind (M10.9.11.1, the owner's adoption).

The fixtures are the CAPTURED protocol shapes: the urlset from
sitemaps.org (fetched live 2026-12-04) and a hand-built index (the
index shape is the same protocol's second document type). A7: the
fetch is faked - no network in the suite.
"""

from __future__ import annotations

from buyerintel.db.models import Source
from buyerintel.sources.discover import discover_sitemap, parse_sitemap

URLSET = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
\t<url>
\t\t<loc>https://acme.example/</loc>
\t\t<lastmod>2016-11-21</lastmod>
\t</url>
\t<url>
\t\t<loc>https://acme.example/exhibitors</loc>
\t</url>
\t<url>
\t\t<loc>https://acme.example/de/</loc>
\t</url>
\t<url>
\t\t<loc>https://acme.example/contact</loc>
\t</url>
</urlset>
"""

INDEX = """<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
\t<sitemap>
\t\t<loc>https://acme.example/sitemap-pages.xml</loc>
\t</sitemap>
\t<sitemap>
\t\t<loc>https://acme.example/sitemap-shop.xml</loc>
\t</sitemap>
</sitemapindex>
"""

CHILD_PAGES = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
\t<url><loc>https://acme.example/exhibitors/a</loc></url>
\t<url><loc>https://acme.example/exhibitors/b</loc></url>
</urlset>
"""

SHOP_PAGES = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
\t<url><loc>https://acme.example/shop/a</loc></url>
\t<url><loc>https://acme.example/shop/b</loc></url>
</urlset>
"""


def test_parse_sitemap_urlset_and_index():
    pages, children = parse_sitemap(URLSET)
    assert pages == ["https://acme.example/",
                     "https://acme.example/exhibitors",
                     "https://acme.example/de/",
                     "https://acme.example/contact"]
    assert children == []
    pages2, children2 = parse_sitemap(INDEX)
    assert pages2 == []
    assert children2 == ["https://acme.example/sitemap-pages.xml",
                         "https://acme.example/sitemap-shop.xml"]


def test_parse_sitemap_malformed_is_empty():
    assert parse_sitemap("<html>not a sitemap") == ([], [])


def _fake_fetcher(docs: dict[str, str], calls: list):
    def fetch(url):
        calls.append(url)
        if url not in docs:
            raise RuntimeError(f"no doc for {url}")
        return docs[url]

    return fetch


def test_discover_upserts_rows_and_is_idempotent(session):
    calls: list = []
    fetch = _fake_fetcher({"https://acme.example/sitemap.xml": URLSET},
                          calls)
    out = discover_sitemap(session, "https://acme.example/sitemap.xml",
                           fetch=fetch)
    assert out["added"] == 4 and not out["errors"]
    from buyerintel.db.models import Source

    rows = session.query(Source).all()
    assert len(rows) == 4
    assert all(r.discovered_via == "sitemap" for r in rows)
    assert all(r.host == "acme.example" for r in rows)
    # the second run: the registry dedupes - nothing new
    out2 = discover_sitemap(session, "https://acme.example/sitemap.xml",
                            fetch=fetch)
    assert out2["added"] == 0
    assert len(session.query(Source).all()) == 4


def test_discover_filters_by_include_patterns(session):
    calls: list = []
    fetch = _fake_fetcher({"https://acme.example/sitemap.xml": URLSET},
                          calls)
    out = discover_sitemap(session, "https://acme.example/sitemap.xml",
                           include=("*exhibitor*",), fetch=fetch)
    assert out["added"] == 1
    from buyerintel.db.models import Source

    assert session.query(Source).one().url.endswith("/exhibitors")


def test_discover_recurses_into_an_index_bounded(session):
    docs = {
        "https://acme.example/sitemap.xml": INDEX,
        "https://acme.example/sitemap-pages.xml": CHILD_PAGES,
        "https://acme.example/sitemap-shop.xml": SHOP_PAGES,
    }
    calls: list = []
    fetch = _fake_fetcher(docs, calls)
    out = discover_sitemap(session, "https://acme.example/sitemap.xml",
                           fetch=fetch)
    assert out["children"] == 2
    assert out["added"] == 4
    assert sorted(c for c in calls if c.endswith(".xml")) == sorted(docs)


def test_discover_max_urls_caps(session):
    calls: list = []
    fetch = _fake_fetcher({"https://acme.example/sitemap.xml": URLSET},
                          calls)
    out = discover_sitemap(session, "https://acme.example/sitemap.xml",
                           max_urls=2, fetch=fetch)
    assert out["added"] == 2
    assert len(session.query(Source).all()) == 2


def test_discover_a_fetch_failure_is_honest(session):
    calls: list = []
    fetch = _fake_fetcher({}, calls)
    out = discover_sitemap(session, "https://acme.example/sitemap.xml",
                           fetch=fetch)
    assert out["added"] == 0
    assert out["errors"] and "fetch" in out["errors"][0]
