"""Shared selftest plumbing (04_M9 s8.7, task M9.5.6).

Every verified adapter's selftest runs ONE fixed harmless live query and
maps the outcome onto the s8.7 vocabulary: results -> ok, a block/challenge
-> blocked, a fetched page without parseable results -> parse_failed.
Unverified adapters report unverified (no fixture, no network - their
shared base already does).
"""

from __future__ import annotations

from buyerintel.search.adapters.base import SelftestResult


def live_query_selftest(engine: str, fetch, *, probe_query: str) -> SelftestResult:
    """Run the fixed harmless query via `fetch(query, max_results=1)` and
    classify the outcome."""
    try:
        rows = fetch(probe_query, max_results=1)
    except Exception as exc:  # noqa: BLE001 - any failure is classified
        detail = str(exc)[:200]
        lower = detail.lower()
        if "no results" in lower:
            # e.g. ddgs raises RuntimeError('No results found.') on an
            # empty page - the engine answered, nothing parsed
            return SelftestResult(
                engine=engine,
                ok=False,
                detail="page fetched, no results parsed",
                status="parse_failed",
                result_count=0,
            )
        captcha = (
            "captcha" in lower
            or "challenge" in lower
            or "blocked" in lower
            or getattr(exc, "captcha", False)
        )
        return SelftestResult(
            engine=engine,
            ok=False,
            detail=f"blocked: {detail}" if captcha else detail,
            status="blocked",
            result_count=0,
        )
    if rows:
        return SelftestResult(
            engine=engine,
            ok=True,
            detail="live query returned results",
            status="ok",
            result_count=len(rows),
        )
    return SelftestResult(
        engine=engine,
        ok=False,
        detail="page fetched, no results parsed",
        status="parse_failed",
        result_count=0,
    )
