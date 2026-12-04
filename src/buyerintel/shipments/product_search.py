"""The ImportYeti product/HS search flow (M10.9.11b.1, the BOL build
order's first task).

The captured facts (2026-12-04, all live - the capture log):

- The company/supplier PROFILE pages are fully server-rendered - the
  counterparts table (a buyer's suppliers, a supplier's customers)
  carries the lead candidates. BUT a plain HTTP client (httpx with a
  browser UA) hits a Cloudflare MANAGED CHALLENGE (403) - the profile
  fetch rides the existing rung ladder (rung3 scrapling/camoufox,
  FlareSolverr, the CAPTCHA chain) once the browser stack is installed;
  until then the connector degrades honestly (the M7 pattern).
- The SEARCH page is a Next.js shell: the result rows are
  client-rendered (animate-pulse skeletons over plain HTTP, zero
  company links) and the JSON endpoints 403 plain probes. The search
  therefore needs the rung-3 browser too - the state machine reports
  "challenge"/"skeleton" honestly instead of inventing rows.

The parsers here are written from the captured fixtures
(tests/fixtures/importyeti/): the profile counterparts table (row
cells [name+location+link, activity bar, "14,363" + descriptions,
filler]) and the rendered-search anchor contract (href
"company/<slug>", documented in ImportYeti's own API sample:
company_url "company/wal-mart").

A7: no network in the suite - the fetch is a seam
(`_default_search_fetch`, faked in the tests).
"""

from __future__ import annotations

import re

from buyerintel.shipments.csv_import import match_or_create_company

BASE = "https://www.importyeti.com"

COMPANY_LINK_RE = re.compile(
    r'href="(?:https?://www\.importyeti\.com)?(/company/[a-z0-9-]+)"[^>]*>'
    r"\s*([^<]{2,200}?)\s*</a>", re.I)
ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.I | re.S)
CELL_RE = re.compile(r"<t[dh][^>]*>(.*?)</t[dh]>", re.I | re.S)
LINK_RE = re.compile(r'<a[^>]+href="(?:https?://www\.importyeti\.com)?'
                     r'(/(?:company|supplier)/[a-z0-9-]+)"[^>]*>(.*?)</a>',
                     re.I | re.S)
NUM_RE = re.compile(r"^\d{1,3}(?:,\d{3})+|\b\d{1,3}(?:,\d{3})+\b")
TAG_RE = re.compile(r"<[^>]+>")


def _text(fragment: str) -> str:
    import html as html_mod

    stripped = TAG_RE.sub(" ", fragment)
    stripped = stripped.replace("\u200c", " ")
    return re.sub(r"\s+", " ", html_mod.unescape(stripped)).strip()


def parse_search_results(html: str) -> dict:
    """One search-page fetch -> {state, companies}.

    state: "challenge" (a Cloudflare wall), "skeleton" (the client-
    rendered shell - the rung-3 browser is required), "ok" (rendered
    result rows - the company anchors), "empty". Never invents rows.
    """
    if not html or not html.strip():
        return {"state": "empty", "companies": []}
    if "_cf_chl_opt" in html:
        return {"state": "challenge", "companies": []}
    seen: dict[str, dict] = {}
    for href, label in COMPANY_LINK_RE.findall(html):
        slug = href.split("/company/", 1)[1].strip("/")
        if not slug or slug in seen:
            continue
        seen[slug] = {"slug": slug, "name": _text(label)}
    if seen:
        return {"state": "ok", "companies": list(seen.values())}
    if "animate-pulse" in html:
        return {"state": "skeleton", "companies": []}
    return {"state": "empty", "companies": []}


def build_search_url(query: str, *, mode: str = "product",
                     page: int = 1) -> str:
    """The search URL: the product mode and the HS mode are the same
    endpoint today (the captured search page carries the Companies &
    Suppliers / Product Finder by HS Code tabs on one route)."""
    from urllib.parse import urlencode

    url = f"{BASE}/search?{urlencode({'q': query or ''})}"
    if page and page > 1:
        url += f"&page={int(page)}"
    return url


def parse_counterpart_table(html: str) -> list[dict]:
    """The profile page's counterparts table (the buyer's suppliers or
    the supplier's customers - the same row shape, captured):
    [{name, slug, location, total_shipments}]. Only rows LINKED to a
    profile parse (the "Missing in source document" marker rows have
    no link and are skipped honestly)."""
    rows: list[dict] = []
    seen: set[str] = set()
    for tr in ROW_RE.findall(html):
        cells = CELL_RE.findall(tr)
        if len(cells) < 3:
            continue
        link = LINK_RE.search(cells[0])
        if not link:
            continue  # the omitted-data marker rows
        href = link.group(1)
        slug = href.split("/", 2)[2].strip("/")
        if slug in seen:
            continue
        seen.add(slug)
        name = _text(link.group(2))
        location = _text(cells[0])
        location = location.replace(name, "", 1).strip(" ,")
        first_cell2 = _text(cells[2])
        m = NUM_RE.search(first_cell2)
        total = int(m.group(0).replace(",", "")) if m else None
        rows.append({"name": name, "slug": slug, "path": href,
                     "location": location or None,
                     "total_shipments": total})
    return rows


def _default_search_fetch(url: str) -> str:
    """The production fetch seam: plain HTTP today (the captured
    verdict: the challenge/skeleton states) - the owner's rung-3
    browser fetch plugs in here without a redesign (pass fetch=)."""
    import httpx

    from buyerintel.shipments.us_bol import USER_AGENT

    response = httpx.get(url, headers={"User-Agent": USER_AGENT},
                         timeout=30.0, follow_redirects=True)
    return response.text


def search_companies(session, query: str, *, mode: str = "product",
                     page: int = 1, fetch=None, max_candidates: int = 25,
                     create: bool = True) -> dict:
    """The product/HS search: fetch the search page, parse the result
    rows, match-or-create the candidate Companies (the csv importer's
    helper - the dedupe is the name normalization). Returns
    {state, candidates, created, url} - the challenge/skeleton states
    create nothing (honest)."""
    url = build_search_url(query, mode=mode, page=page)
    do_fetch = fetch or _default_search_fetch
    try:
        html = do_fetch(url)
    except Exception as exc:  # noqa: BLE001 - the network is not a crash
        return {"state": "error", "companies": [], "candidates": [],
                "created": 0, "url": url, "note": str(exc)[:160]}
    parsed = parse_search_results(html)
    out = {"state": parsed["state"], "companies": parsed["companies"],
           "candidates": [], "created": 0, "url": url}
    if parsed["state"] != "ok" or not create:
        return out
    for cand in parsed["companies"][:max_candidates]:
        company, created = match_or_create_company(session, cand["name"])
        if company is None:
            continue
        out["candidates"].append({"company_id": company.id,
                                  "name": company.canonical_name,
                                  "slug": cand["slug"]})
        if created:
            out["created"] += 1
    session.flush()
    return out


def run_for_product(session, source, query: str, *, mode: str = "product",
                    page: int = 1, max_candidates: int = 5,
                    search_fetch=None) -> list[dict]:
    """The product mode end-to-end: search -> the candidate companies ->
    the existing per-company run (fetch_shipments + normalize +
    upsert_shipment) for each. Returns the per-company run stats. The
    search states short-circuit honestly: a challenge/skeleton yields
    one stats entry saying so, never invented shipments."""
    found = search_companies(session, query, mode=mode, page=page,
                             fetch=search_fetch)
    if found["state"] != "ok":
        return [{"source": source.name, "search_state": found["state"],
                 "note": found.get("note", "no rendered result rows")}]
    from buyerintel.db.models import Company

    results = []
    for cand in found["candidates"][:max_candidates]:
        company = session.get(Company, cand["company_id"])
        if company is None:
            continue
        results.append(source.run_for_company(company))
    return results
