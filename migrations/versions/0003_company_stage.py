"""0003_company_stage: per-company stage gating (04_M9 s4.3).

One row per (company_id, stage); stage names: light, score, deep, people,
paid; status: pending|running|done|skipped|failed. Replaces the single-row
`enrich_checkpoint` for gating; the checkpoint stays for the coverage meters
(compatibility shim, M9.4.4). Backfill of existing data happens in
`0004_backfill` - this revision only creates the table.
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_company_stage"
down_revision: str | None = "0002_pipeline_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('company_stage',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('company_id', sa.Integer(), nullable=False),
    sa.Column('stage', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('detail', sa.JSON(), nullable=True),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['company_id'], ['company.id']),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('company_id', 'stage')
    )


def downgrade() -> None:
    op.drop_table('company_stage')
