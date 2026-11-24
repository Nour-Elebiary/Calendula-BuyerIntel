"""0004_backfill: fill the profile and stage state of existing data (04_M9 s4.4).

- `display_name`: the first `company_alias` with kind 'trade' whose lowercase
  form equals `canonical_name` after normalization; otherwise the first alias;
  otherwise `canonical_name.title()`. The alias-normalization is implemented
  inline (lowercase + whitespace collapse): migrations must be frozen
  snapshots and may not import application code.
- `website_url`: `'https://' + domain` where `domain` is not NULL.
- `richness`: the s5.4 classification inline (see the precedence note in
  docs/DECISIONS.md). `needs`: NULL.
- `company_stage` rows for every company derived from `enrich_checkpoint`:
  any recorded stage -> light=done; s3+ -> deep=done; stage s5 without a
  skip detail (and a tier) -> people=done; a 'tier 3' skip -> people=skipped;
  'awaiting tier' or tier NULL -> people=pending (the deadlock fix);
  tier NULL -> score=pending, otherwise done; s7 complete -> paid=done.
  Companies without a checkpoint get all five stages pending.

No jobs are enqueued here (s4.4); after upgrade the owner runs
`buyerintel pipeline-kickstart` (M9.4.6).
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_backfill"
down_revision: str | None = "0003_company_stage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _plain(value: str) -> str:
    """Normalize a name for the display_name comparison (s4.4)."""
    return " ".join(value.lower().split())


def upgrade() -> None:
    conn = op.get_bind()

    # website_url: 'https://' + domain where domain is not NULL
    conn.execute(sa.text(
        "UPDATE company SET website_url = 'https://' || domain "
        "WHERE domain IS NOT NULL AND website_url IS NULL"))

    # richness per s5.4; precedence rich > site_only > located > name_only.
    # profile_link / url_only need source-site data existing companies do not
    # have yet, so the backfill never produces them.
    conn.execute(sa.text(
        "UPDATE company SET richness = 'rich' "
        "WHERE richness IS NULL AND domain IS NOT NULL AND country IS NOT NULL "
        "AND (EXISTS (SELECT 1 FROM contact_point cp "
        "             WHERE cp.owner_type = 'company' AND cp.owner_id = company.id "
        "               AND cp.kind = 'email') "
        "  OR EXISTS (SELECT 1 FROM contact_point cp "
        "             WHERE cp.owner_type = 'company' AND cp.owner_id = company.id "
        "               AND cp.kind = 'phone'))"))
    conn.execute(sa.text(
        "UPDATE company SET richness = 'site_only' "
        "WHERE richness IS NULL AND domain IS NOT NULL"))
    conn.execute(sa.text(
        "UPDATE company SET richness = 'located' "
        "WHERE richness IS NULL AND domain IS NULL "
        "AND (country IS NOT NULL OR city IS NOT NULL OR address IS NOT NULL)"))
    conn.execute(sa.text(
        "UPDATE company SET richness = 'name_only' WHERE richness IS NULL"))

    # display_name (s4.4): trade alias equal to the canonical form after
    # normalization; else the first alias; else canonical_name.title().
    # Python loop: SQLite has no title() and migrations cannot import app code.
    aliases: dict[int, list[tuple[str, str | None]]] = {}
    for company_id, alias, kind in conn.execute(sa.text(
            "SELECT company_id, alias, kind FROM company_alias "
            "ORDER BY id")).fetchall():
        aliases.setdefault(company_id, []).append((alias, kind))
    for company_id, canonical in conn.execute(sa.text(
            "SELECT id, canonical_name FROM company "
            "WHERE display_name IS NULL")).fetchall():
        chosen = None
        for alias, kind in aliases.get(company_id, []):
            if kind == "trade" and _plain(alias) == _plain(canonical):
                chosen = alias
                break
        if chosen is None and aliases.get(company_id):
            chosen = aliases[company_id][0][0]
        if chosen is None:
            chosen = canonical.title()
        conn.execute(sa.text("UPDATE company SET display_name = :n WHERE id = :i"),
                     {"n": chosen, "i": company_id})

    # company_stage rows for every company (s4.4). updated_at is UTC
    # (CURRENT_TIMESTAMP in SQLite); the model default matches.
    # score: tier NULL -> pending (s4.4), else done (scoring happened)
    conn.execute(sa.text(
        "INSERT INTO company_stage (company_id, stage, status, updated_at) "
        "SELECT id, 'score', CASE WHEN tier IS NULL THEN 'pending' ELSE 'done' END, "
        "CURRENT_TIMESTAMP FROM company"))
    # light: done when a checkpoint recorded any completed stage
    conn.execute(sa.text(
        "INSERT INTO company_stage (company_id, stage, status, updated_at) "
        "SELECT c.id, 'light', "
        "CASE WHEN ec.stage IS NOT NULL AND ec.stage <> '' THEN 'done' "
        "ELSE 'pending' END, CURRENT_TIMESTAMP "
        "FROM company c LEFT JOIN enrich_checkpoint ec ON ec.company_id = c.id"))
    # deep: done when the checkpoint reached s3 or beyond
    conn.execute(sa.text(
        "INSERT INTO company_stage (company_id, stage, status, updated_at) "
        "SELECT c.id, 'deep', "
        "CASE WHEN ec.stage IN ('s3', 's4', 's5', 's6', 's7') THEN 'done' "
        "ELSE 'pending' END, CURRENT_TIMESTAMP "
        "FROM company c LEFT JOIN enrich_checkpoint ec ON ec.company_id = c.id"))
    # people: done only when stage s5 itself is recorded WITHOUT a skip detail
    # and a tier exists; a 'tier 3' skip becomes skipped (detail kept, matches
    # the PEOPLE job's s6.2 rule); 'awaiting tier', tier NULL, no checkpoint
    # and stage s6/s7 (where the s5 detail is lost) stay pending - re-running
    # people discovery is safe and this cannot mark anyone done wrongly.
    conn.execute(sa.text(
        "INSERT INTO company_stage (company_id, stage, status, detail, updated_at) "
        "SELECT c.id, 'people', "
        "CASE "
        "WHEN ec.stage = 's5' AND c.tier IS NOT NULL "
        "AND (ec.detail IS NULL OR json_extract(ec.detail, '$.skipped') IS NULL) "
        "THEN 'done' "
        "WHEN ec.stage = 's5' "
        "AND json_extract(ec.detail, '$.skipped') LIKE 'tier 3%' "
        "THEN 'skipped' "
        "ELSE 'pending' END, "
        "CASE WHEN ec.stage = 's5' "
        "AND json_extract(ec.detail, '$.skipped') LIKE 'tier 3%' "
        "THEN ec.detail END, "
        "CURRENT_TIMESTAMP "
        "FROM company c LEFT JOIN enrich_checkpoint ec ON ec.company_id = c.id"))
    # paid: done when the s7 stage completed; otherwise pending
    conn.execute(sa.text(
        "INSERT INTO company_stage (company_id, stage, status, updated_at) "
        "SELECT c.id, 'paid', "
        "CASE WHEN ec.stage = 's7' AND ec.status = 'done' THEN 'done' "
        "ELSE 'pending' END, CURRENT_TIMESTAMP "
        "FROM company c LEFT JOIN enrich_checkpoint ec ON ec.company_id = c.id"))


def downgrade() -> None:
    conn = op.get_bind()
    # 0003 state: no company_stage rows and the backfilled company columns NULL
    conn.execute(sa.text("DELETE FROM company_stage"))
    conn.execute(sa.text(
        "UPDATE company SET display_name = NULL, website_url = NULL, "
        "richness = NULL"))
