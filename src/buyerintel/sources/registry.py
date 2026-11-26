"""Sources registry (04_M9 s7.2, task M9.3.4).

All five seeding methods end in `upsert_source`: it normalizes the URL
(strip tracking parameters and fragments, lowercase host, keep path) and
enforces the unique URL index (`uq_source_url_lower` on lower(url)).
Method 1's expo seeding lives in migration `0005_seed_sources`, executed
once by `buyerintel sources-seed`; the search part is M9.5.7. Method 5 is
the CLI/UI paste path (`discovered_via='manual'`) - probing is M9.3.5.
"""
from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from buyerintel.db.models import Source
from buyerintel.timeutil import utcnow

# URL kinds accepted in source.kind (s7.1)
KINDS = ("expo", "directory", "association", "chamber", "marketplace", "other")

# Tracking parameters stripped during normalization (s7.2: "strip tracking
# parameters and fragments"). All utm_* variants plus common click ids.
_TRACKING = {
    "fbclid", "gclid", "msclkid", "dclid", "yclid", "twclid", "igshid",
    "mc_cid", "mc_eid", "_hsenc", "_hsmi", "vero_id", "wickedid",
}


def normalize_source_url(url: str) -> str:
    """Scheme + lowercase host + path (+ non-tracking query), no fragment.

    A bare domain (no scheme) gets https:// so pasted URLs still work.
    A query made entirely of tracking parameters is dropped; a clean query
    is kept verbatim.
    """
    raw = (url or "").strip()
    if raw and "://" not in raw:
        raw = "https://" + raw
    parts = urlsplit(raw)
    host = (parts.hostname or "").lower()
    if not host:
        raise ValueError(f"not a usable URL: {url!r}")
    netloc = host if not parts.port else f"{host}:{parts.port}"
    query = parts.query
    if query:
        pairs = [(k, v) for k, v in parse_qsl(query, keep_blank_values=True)
                 if not k.lower().startswith("utm_") and k.lower() not in _TRACKING]
        query = urlencode(pairs) if pairs else ""
    return urlunsplit((parts.scheme.lower() or "https", netloc, parts.path,
                       query, ""))


def upsert_source(
    session: Session,
    url: str,
    *,
    kind: str | None = None,
    name: str | None = None,
    country: str | None = None,
    recipe: str | None = None,
    discovered_via: str = "manual",
) -> Source:
    """Upsert one registry row by normalized URL (s7.2) and return it.

    The second call for the same URL returns the existing row; only EMPTY
    fields (kind/name/country/recipe) are filled from the new values, and
    the first `discovered_via`/`discovered_at` stay (a source keeps the
    story of how it was first found). `recipe` is a config/sites/ stem.
    """
    if kind is not None and kind not in KINDS:
        raise ValueError(f"unknown source kind: {kind!r} (one of {KINDS})")
    normalized = normalize_source_url(url)
    host = urlsplit(normalized).hostname
    existing = session.scalar(
        select(Source).where(func.lower(Source.url) == normalized.lower())
    )
    if existing is not None:
        if existing.kind is None and kind is not None:
            existing.kind = kind
        if not (existing.name or "").strip() and (name or "").strip():
            existing.name = name.strip()
        if not (existing.country or "").strip() and (country or "").strip():
            existing.country = country.strip()
        if not (existing.recipe or "").strip() and (recipe or "").strip():
            existing.recipe = recipe.strip()
        session.flush()
        return existing
    row = Source(
        kind=kind,
        name=(name or "").strip() or None,
        url=normalized,
        host=host,
        country=country,
        recipe=(recipe or "").strip() or None,
        status="new",
        discovered_via=discovered_via,
        discovered_at=utcnow(),
    )
    session.add(row)
    session.flush()
    return row
