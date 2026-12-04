"""The sitemap URL-discovery kind (M10.9.11.1, the owner's adoption):
the cheapest source-side discovery - ONE fetch per domain yields every
list page (the /exhibitors, /members, /companies paths), no search
engine, no key, no quota.

The sitemap protocol's shapes (captured LIVE 2026-12-04 from
sitemaps.org itself - the protocol's own site):
- the urlset: `<urlset ...><url><loc>...</loc><lastmod>...</lastmod></url></urlset>`,
- the index: `<sitemapindex ...><sitemap><loc>child</loc></sitemap></sitemapindex>`
  - recursed into with a bounded depth.

Candidates land in the Source registry (upsert_source,
discovered_via='sitemap' - the registry dedupes by normalized URL, so
re-runs add nothing). A7: the fetch is faked with the captured
fixtures; no network in the suite.
"""

from __future__ import annotations

import fnmatch
import logging
from urllib.parse import urlsplit

log = logging.getLogger(__name__)

MAX_SITEMAP_DEPTH = 2


def parse_sitemap(xml_text: str) -> tuple[list[str], list[str]]:
    """One sitemap document -> (page urls, child sitemap urls).

    Handles both the protocol shapes; a namespace-agnostic parse (the
    loc elements carry the namespace prefix in the raw XML - the
    regex/ElementTree strip it). Malformed XML = empty, honest."""
    import xml.etree.ElementTree as ET

    pages: list[str] = []
    children: list[str] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return [], []
    tag = root.tag.rsplit("}", 1)[-1]
    for el in root.iter():
        name = el.tag.rsplit("}", 1)[-1]
        if name != "loc" or not (el.text or "").strip():
            continue
        loc = el.text.strip()
        if tag == "sitemapindex":
            children.append(loc)
        elif name == "loc" and tag == "urlset":
            pages.append(loc)
    return pages, children


def _host(url: str) -> str:
    return urlsplit(url).hostname or ""


def _matches(url: str, *, include: tuple[str, ...],
             exclude: tuple[str, ...]) -> bool:
    """fnmatch patterns against the URL (include=all by default; any
    exclude pattern drops it)."""
    if exclude and any(fnmatch.fnmatch(url, pat) for pat in exclude):
        return False
    if not include:
        return True
    return any(fnmatch.fnmatch(url, pat) for pat in include)


def discover_sitemap(
    session, sitemap_url: str, *, include: tuple[str, ...] = (),
    exclude: tuple[str, ...] = (), max_urls: int = 500, kind: str | None =
    None, depth: int = 0, fetch=None, host_of: str | None = None,
) -> dict:
    """Fetch one sitemap (or index), upsert every matching URL into the
    Source registry (discovered_via='sitemap'). Returns {pages_seen,
    added, children, errors} - a fetch/parse failure is an honest error
    entry, never a crash."""
    from sqlalchemy import func, select

    from buyerintel.db.models import Source
    from buyerintel.sources.registry import normalize_source_url, upsert_source

    fetch = fetch or _default_fetch
    out: dict = {"pages_seen": 0, "added": 0, "children": 0, "errors": []}
    try:
        xml_text = fetch(sitemap_url)
    except Exception as exc:  # noqa: BLE001 - honest, recorded
        out["errors"].append(f"fetch {sitemap_url}: {str(exc)[:120]}")
        return out
    pages, children = parse_sitemap(xml_text)
    if not pages and not children:
        out["errors"].append(f"parse {sitemap_url}: no urls (not a "
                             "sitemap or empty)")
        return out
    host = host_of or _host(sitemap_url)
    for url in pages:
        out["pages_seen"] += 1
        if out["added"] >= max_urls:
            break
        if urlsplit(url).hostname != host:
            continue  # a sitemap lists its own host's pages
        if not _matches(url, include=tuple(include),
                        exclude=tuple(exclude)):
            continue
        normalized = normalize_source_url(url)
        exists = session.scalar(
            select(Source).where(
                func.lower(Source.url) == normalized.lower()))
        upsert_source(session, url, kind=kind, discovered_via="sitemap")
        if exists is None:      # count ONLY genuinely-new rows
            out["added"] += 1
    session.flush()
    if depth < MAX_SITEMAP_DEPTH:
        for child in children[:max_urls]:
            out["children"] += 1
            sub = discover_sitemap(
                session, child, include=include, exclude=exclude,
                max_urls=max_urls - out["added"], kind=kind,
                depth=depth + 1, fetch=fetch, host_of=host)
            out["pages_seen"] += sub["pages_seen"]
            out["added"] += sub["added"]
            out["errors"].extend(sub["errors"])
    return out


def _default_fetch(url: str) -> str:
    from buyerintel.market.common import polite_get

    return polite_get(url).text
