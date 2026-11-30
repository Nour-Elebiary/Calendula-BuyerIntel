"""0006_access_tables: the access layer's tables (05_M10 sections 6 and
10.8, task M10.1.1) plus the S3 deferrals counter and the search-run
outcome columns (s11.4).

- Six new tables: captcha_solve, proxy, proxy_host_state,
  fingerprint_profile, session_state, access_attempt. All high volume or
  sensitive: their names are added to db/audit.py AUDIT_EXCLUDE in the
  same commit.
- work_item.deferrals: the S3 counter incremented by queue.defer() when a
  job is re-queued without consuming an attempt.
- search_run.outcome + search_run.engine_chain: the router's final outcome
  class and the engines tried, each with its outcome (s11.4).

Add tables and nullable/defaulted columns only (04_M9 s4): old rows stay
valid; nothing is dropped or renamed. Datetimes are naive UTC.
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_access_tables"
down_revision: str | None = "0005_seed_sources"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('captcha_solve',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('ts', sa.DateTime(), nullable=True),
    sa.Column('provider', sa.String(length=30), nullable=True),
    sa.Column('challenge_type', sa.String(length=30), nullable=True),
    sa.Column('host', sa.String(length=120), nullable=True),
    sa.Column('ok', sa.Boolean(), nullable=True),
    sa.Column('latency_ms', sa.Integer(), nullable=True),
    sa.Column('task_id', sa.String(length=80), nullable=True),
    sa.Column('error', sa.String(length=300), nullable=True),
    sa.Column('reported_bad', sa.Boolean(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_captcha_solve_ts', 'captcha_solve', ['ts'])
    op.create_index('ix_captcha_solve_provider_ts', 'captcha_solve',
                    ['provider', 'ts'])

    op.create_table('proxy',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('url_hash', sa.String(length=64), nullable=False),
    sa.Column('display', sa.String(length=120), nullable=True),
    sa.Column('scheme', sa.String(length=10), nullable=True),
    sa.Column('kind', sa.String(length=12), nullable=True),
    sa.Column('country', sa.String(length=60), nullable=True),
    sa.Column('tags', sa.JSON(), nullable=True),
    sa.Column('source', sa.String(length=10), nullable=True),
    sa.Column('status', sa.String(length=12), nullable=True),
    sa.Column('success_ema', sa.Float(), nullable=True),
    sa.Column('latency_ms_ema', sa.Integer(), nullable=True),
    sa.Column('fail_streak', sa.Integer(), nullable=True),
    sa.Column('uses', sa.Integer(), nullable=True),
    sa.Column('last_used', sa.DateTime(), nullable=True),
    sa.Column('last_ok', sa.DateTime(), nullable=True),
    sa.Column('last_checked', sa.DateTime(), nullable=True),
    sa.Column('added_at', sa.DateTime(), nullable=True),
    sa.Column('quarantine_reason', sa.String(length=80), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('url_hash')
    )

    op.create_table('proxy_host_state',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('proxy_id', sa.Integer(), nullable=False),
    sa.Column('host', sa.String(length=120), nullable=True),
    sa.Column('cooling_until', sa.DateTime(), nullable=True),
    sa.Column('fails', sa.Integer(), nullable=True),
    sa.Column('oks', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['proxy_id'], ['proxy.id']),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('proxy_id', 'host')
    )

    op.create_table('fingerprint_profile',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('spec', sa.JSON(), nullable=True),
    sa.Column('country', sa.String(length=60), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=True),
    sa.Column('last_used_at', sa.DateTime(), nullable=True),
    sa.Column('uses', sa.Integer(), nullable=True),
    sa.Column('blocks', sa.Integer(), nullable=True),
    sa.Column('retired', sa.Boolean(), nullable=True),
    sa.Column('user_data_dir', sa.String(length=260), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )

    op.create_table('session_state',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('host', sa.String(length=120), nullable=True),
    sa.Column('profile_id', sa.Integer(), nullable=True),
    sa.Column('proxy_id', sa.Integer(), nullable=True),
    sa.Column('cookies', sa.JSON(), nullable=True),
    sa.Column('user_agent', sa.String(length=400), nullable=True),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.Column('expires_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['profile_id'], ['fingerprint_profile.id']),
    sa.ForeignKeyConstraint(['proxy_id'], ['proxy.id']),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('host', 'profile_id', 'proxy_id')
    )

    op.create_table('access_attempt',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('ts', sa.DateTime(), nullable=True),
    sa.Column('host', sa.String(length=120), nullable=True),
    sa.Column('host_class', sa.String(length=30), nullable=True),
    sa.Column('rung', sa.Integer(), nullable=True),
    sa.Column('proxy_id', sa.Integer(), nullable=True),
    sa.Column('profile_id', sa.Integer(), nullable=True),
    sa.Column('outcome', sa.String(length=24), nullable=True),
    sa.Column('http_status', sa.Integer(), nullable=True),
    sa.Column('ms', sa.Integer(), nullable=True),
    sa.Column('bytes', sa.Integer(), nullable=True),
    sa.Column('challenge', sa.String(length=30), nullable=True),
    sa.Column('solver', sa.String(length=30), nullable=True),
    sa.Column('note', sa.String(length=200), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_access_attempt_ts', 'access_attempt', ['ts'])
    op.create_index('ix_access_attempt_host_ts', 'access_attempt',
                    ['host', 'ts'])

    # S3 deferrals counter: server_default so existing rows get 0
    op.add_column('work_item',
                  sa.Column('deferrals', sa.Integer(), nullable=False,
                            server_default='0'))
    # s11.4: the router's final outcome and the engines tried
    op.add_column('search_run',
                  sa.Column('outcome', sa.String(length=24), nullable=True))
    op.add_column('search_run',
                  sa.Column('engine_chain', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('search_run', 'engine_chain')
    op.drop_column('search_run', 'outcome')
    op.drop_column('work_item', 'deferrals')
    op.drop_index('ix_access_attempt_host_ts', table_name='access_attempt')
    op.drop_index('ix_access_attempt_ts', table_name='access_attempt')
    op.drop_table('access_attempt')
    op.drop_table('session_state')
    op.drop_table('fingerprint_profile')
    op.drop_table('proxy_host_state')
    op.drop_table('proxy')
    op.drop_index('ix_captcha_solve_provider_ts', table_name='captcha_solve')
    op.drop_index('ix_captcha_solve_ts', table_name='captcha_solve')
    op.drop_table('captcha_solve')