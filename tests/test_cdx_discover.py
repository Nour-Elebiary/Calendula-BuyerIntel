"""The Wayback CDX URL-discovery kind (M10.9.11.2, the owner's
adoption): web.archive.org's CDX server lists EVERY URL ever captured
for a domain - the exhibitor-list unlock including DEAD sites (a page
gone today still shows its historic /exhibitors* URLs).

The response shape is captured LIVE (2026-12-04, the capture log):
GET https://web.archive.org/cdx/search/cdx?url=<domain>/<path>*&output=json
&collapse=urlkey&limit=N -> [[urlkey, timestamp, original, mimetype,
statuscode, digest, length], ...] (a header row first). The shape is
also the documented CDX API contract.

Candidates land in the Source registry (discovered_via='cdx', the
same dedupe as the sitemap kind). A7: the fetch is faked with the
captured fixture; no network in the suite.
"""

from __future__ import annotations

from buyerintel.db.models import Source
from buyerintel.sources.discover import discover_cdx, parse_cdx

# the captured shape (example.com, 3 rows + the header)
CDX = [
    ["urlkey", "timestamp", "original", "mimetype", "statuscode",
     "digest", "length"],
    ["com,example)/", "20020120142510", "http://example.com:80/",
     "text/html", "200", "HT2DYGA5UKZCPBSFVCV3JOBXGW2G5UUA", "1792"],
    ["com,example)/exhibitors", "20150612T101112",
     "http://example.com/exhibitors", "text/html", "200",
     "ABC123", "8123"],
    ["com,example)/exhibitors/2019", "20190612T101112",
     "http://example.com/exhibitors/2019", "text/html", "404",
     "DEF456", "512"],
    ["com,example)/logo.png", "20180612T101112",
     "http://example.com/logo.png", "image/png", "200",
     "GHI789", "2048"],
]


def test_parse_cdx_maps_the_header_row():
    rows = parse_cdx(CDX)
    assert len(rows) == 4
    assert rows[0]["urlkey"] == "com,example)/"
    assert rows[0]["timestamp"] == "20020120142510"
    assert rows[0]["original"] == "http://example.com:80/"
    assert rows[0]["statuscode"] == "200"


def test_parse_cdx_honest_on_an_error_body():
    assert parse_cdx({"error": "blocked"}) == []
    assert parse_cdx([]) == []


def _fake_fetcher(calls: list, payload=None, *, text=None, error=None):
    def fetch(url):
        calls.append(url)
        if error is not None:
            raise error
        return text if text is not None else payload

    return fetch


def test_discover_cdx_builds_the_query_and_upserts(session):
    calls: list = []
    fetch = _fake_fetcher(calls, payload=CDX)
    out = discover_cdx(session, "example.com", path_glob="exhibitors*",
                       fetch=fetch)
    url = calls[0]
    assert url.startswith("https://web.archive.org/cdx/search/cdx?")
    assert "output=json" in url and "collapse=urlkey" in url
    assert "url=example.com/exhibitors%2A" in url
    # only the 200 text/html rows become sources
    assert out["added"] == 1
    row = session.query(Source).one()
    assert row.url == "http://example.com/exhibitors"
    assert row.discovered_via == "cdx"
    assert row.host == "example.com"
    # the second run dedupes
    out2 = discover_cdx(session, "example.com", path_glob="exhibitors*",
                        fetch=fetch)
    assert out2["added"] == 0


def test_discover_cdx_include_filters(session):
    calls: list = []
    fetch = _fake_fetcher(calls, payload=CDX)
    out = discover_cdx(session, "example.com", fetch=fetch,
                       include=("*exhibitors*",))
    assert out["added"] == 1
    out_all = discover_cdx(session, "example.com", fetch=fetch,
                           include=("*exhibitors*",), exclude=("*2019*",))
    assert out_all["added"] == 0  # already in the registry from the first run


def test_discover_cdx_a_fetch_failure_is_honest(session):
    calls: list = []
    fetch = _fake_fetcher(calls, error=RuntimeError("timeout"))
    out = discover_cdx(session, "example.com", fetch=fetch)
    assert out["added"] == 0
    assert out["errors"] and "fetch" in out["errors"][0]


def test_discover_cdx_the_error_body_is_honest(session):
    calls: list = []
    fetch = _fake_fetcher(calls, text='{"error": "blocked"}')
    out = discover_cdx(session, "example.com", fetch=fetch)
    assert out["added"] == 0
    assert out["errors"] and "parse" in out["errors"][0]
