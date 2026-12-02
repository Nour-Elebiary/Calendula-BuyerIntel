"""PROFILE_FOLLOW (04_M9 s5.6, task M9.3.8).

Loads the company's `profile_url` (the contact point kind 'profile'
written at intake), finds the `source` whose host matches (to use its
recipe, s7.5), fetches the page and runs the detail scenario - D2
(JSON-LD Organization/LocalBusiness with the D1 fallback). Returns the
enriched IntakeRow(s); the PROFILE_FOLLOW job passes them straight to
`intake_rows(..., door='A')` so the normal merge rules apply. An empty
return is the failure signal (the router then routes to DOMAIN_FIND).
"""

from __future__ import annotations

import logging
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from buyerintel.access.types import Deferred
from buyerintel.db.models import ContactPoint, Source
from buyerintel.enrich.fetch import BlockedError, FetchLadder
from buyerintel.intake.core import IntakeRow

log = logging.getLogger(__name__)


def _profile_url(session: Session, company) -> str | None:
    """The company's profile contact point (latest first)."""
    row = session.scalars(
        select(ContactPoint)
        .where(
            ContactPoint.owner_type == "company",
            ContactPoint.owner_id == company.id,
            ContactPoint.kind == "profile",
        )
        .order_by(ContactPoint.id.desc())
    ).first()
    return row.value if row is not None else None


def _recipe_for(session: Session, host: str, sites_dir=None):
    """The recipe of the source whose host matches (s5.6, s7.5), or None."""
    if not host:
        return None
    host = host.lower()
    stripped = host.removeprefix("www.")
    for candidate in (stripped, host):
        row = session.scalars(select(Source).where(func.lower(Source.host) == candidate)).first()
        if row is not None:
            from buyerintel.sources.recipes import load_recipe

            recipe, _path = load_recipe(row, sites_dir=sites_dir)
            return recipe
    return None


def _make_render():
    """The real browser render, or None without a browser stack."""
    from buyerintel.sources.scenarios import make_render

    return make_render()


def follow_profile(
    session: Session,
    company,
    *,
    config=None,
    render=None,
    ladder_config: dict | None = None,
    sites_dir=None,
) -> list[IntakeRow]:
    """s5.6: the enriched IntakeRow(s) for the company's profile page.

    Empty list = failure (no profile contact, blocked fetch, JS shell
    without a browser, or nothing extracted) - the job routes to
    DOMAIN_FIND."""
    from buyerintel.sources.scenarios import D2, PageContext, is_js_shell

    profile_url = _profile_url(session, company)
    if not profile_url:
        return []

    host = urlsplit(profile_url).hostname or ""
    recipe = _recipe_for(session, host, sites_dir=sites_dir)

    ladder = FetchLadder(session, config=ladder_config)
    try:
        page = ladder.fetch(profile_url)
    except Deferred:
        raise   # 'not now' - the job handler defers (10.1, M10.5.5)
    except BlockedError as exc:
        log.info("profile follow blocked for %s: %s", profile_url, exc)
        return []
    except Exception as exc:  # noqa: BLE001 - any fetch failure degrades
        log.info("profile follow failed for %s: %s", profile_url, exc)
        return []
    html = page.html or ""
    if is_js_shell(html):
        render = render or _make_render()
        if render is None:
            return []
        try:
            out = render(profile_url)
        except Exception as exc:  # noqa: BLE001
            log.info("profile render failed for %s: %s", profile_url, exc)
            return []
        html = out.html

    ctx = PageContext(url=profile_url, html=html, recipe=recipe)
    # D2 reads the JSON-LD Organization/LocalBusiness first and falls back
    # to D1 for the rest; the recipe (when one exists) travels in the ctx
    result = D2().run(ctx, max_pages=1)
    return result.rows
