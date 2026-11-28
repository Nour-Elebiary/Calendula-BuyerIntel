"""Expo name-to-official-site search (04_M9 s7.2 method 1, task M9.5.7).

For every expo row with no website (status 'unknown'), run the s7.2
query `<expo name> official site exhibitors` (class `expo_page`), then
VERIFY the top result before anything is written: the page must load
(HTTP 200 through the FetchLadder) AND its title or h1 must contain at
least half of the expo name's tokens. Unverified names stay
`status='unknown'` - never write a URL from memory (s7.2).

`search` and the fetch ladder are injectable (tests use fakes).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


def _make_search(session: Session):
    """The real search router; tests replace this."""
    from buyerintel.search.router import SearchRouter

    return SearchRouter(session)


def _make_fetch_ladder(session: Session):
    """The real FetchLadder (s7.2: the page must load through it)."""
    from buyerintel.enrich.fetch import FetchLadder

    return FetchLadder(session)


def _title_tokens(name: str) -> set[str]:
    """Lowercase alnum tokens of the expo name (token = 2+ chars)."""
    return {t for t in re.findall(r"[a-z0-9]{2,}", (name or "").lower()) if not t.isdigit()}


def _page_text(html: str) -> str:
    """<title> + <h1> text, tags stripped."""
    parts: list[str] = []
    for pattern in (r"<title[^>]*>(.*?)</title>", r"<h1[^>]*>(.*?)</h1>"):
        for match in re.findall(pattern, html, re.S | re.I):
            parts.append(re.sub(r"<[^>]+>", " ", match))
    return " ".join(parts).lower()


def _verify(html: str, name: str) -> bool:
    """At least half of the expo name's tokens appear in title/h1 (s7.2)."""
    tokens = _title_tokens(name)
    if not tokens:
        return False
    text = _page_text(html)
    hits = sum(1 for t in tokens if t in text)
    return hits * 2 >= len(tokens)


def find_expo_sites(
    session: Session,
    *,
    search=None,
    max_sites: int | None = None,
) -> dict:
    """One official-site search per URL-less expo; the top verified result
    becomes the expo's source and sets `expo.website` (s7.2 method 1)."""
    from sqlalchemy import select

    from buyerintel.db.models import Expo
    from buyerintel.search.run_query import run_query

    router = search or _make_search(session)
    expos = session.scalars(select(Expo).where(Expo.website.is_(None)).order_by(Expo.id)).all()
    if max_sites is not None:
        expos = expos[:max_sites]

    verified = unverified = 0
    reasons: list[str] = []
    for expo in expos:
        report = run_query(
            session,
            query=f"{expo.name} official site exhibitors",
            query_type="find_sources",
            country=expo.country,
            keep=["expo_page"],
            search=router,
        )
        top = report.kept[0] if report.kept else None
        if top is None:
            unverified += 1
            reasons.append(f"{expo.name}: no expo_page result")
            continue
        # s7.2 verification: the page must load through the ladder ...
        try:
            fetch = _make_fetch_ladder(session)
            result = fetch.fetch(top.url)
            html = result.html or ""
        except Exception as exc:  # noqa: BLE001 - blocked/unreachable is not verified
            unverified += 1
            reasons.append(f"{expo.name}: fetch failed: {str(exc)[:120]}")
            continue
        if not html.strip():
            unverified += 1
            reasons.append(f"{expo.name}: empty page")
            continue
        # ... and its title/h1 must contain at least half of the tokens
        if not _verify(html, expo.name):
            unverified += 1
            reasons.append(f"{expo.name}: title does not match the name")
            continue
        from buyerintel.sources.registry import upsert_source

        source = upsert_source(
            session,
            top.url,
            kind="expo",
            name=expo.name,
            country=expo.country,
            discovered_via="search",
        )
        expo.website = top.url
        expo.source_id = source.id
        verified += 1
    session.flush()
    return {
        "verified": verified,
        "unverified": unverified,
        "skipped": len(expos) - verified - unverified,
        "reasons": reasons,
    }
