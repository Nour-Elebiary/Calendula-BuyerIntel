"""0005_seed_sources: one `expo` row per config/expo_maps stem (04_M9 s7.2
method 1, task M9.3.4) - "existing knowledge" before any search runs.

- One row per file stem in `config/expo_maps/` (excluding `_generic` and
  any other `_`-prefixed map), `status='unknown'`, no URL (website NULL).
- The row is NAMED from the map's `expo:` key (falling back to the stem)
  so `ingest_expo`/`import_workbook` - which get-or-create by that exact
  name - reuse the seeded row instead of creating a duplicate fair.
- Names that already exist (case-insensitive) are skipped, so executing
  the migration is idempotent.

This is a data migration executed once by `buyerintel sources-seed`; it
reads only pathlib/yaml and the config directory relative to the repo
root - never application code. The search part of method 1 (finding each
expo's official site) is M9.5.7.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import sqlalchemy as sa
import yaml
from alembic import op

revision: str = "0005_seed_sources"
down_revision: str | None = "0004_backfill"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _expo_rows() -> list[tuple[str, str]]:
    """(stem, expo name) per config/expo_maps yaml, excluding _* maps."""
    maps_dir = _REPO_ROOT / "config" / "expo_maps"
    if not maps_dir.is_dir():
        return []
    out: list[tuple[str, str]] = []
    for map_path in sorted(maps_dir.glob("*.yaml")):
        if map_path.stem.startswith("_"):
            continue
        try:
            mapping = yaml.safe_load(map_path.read_text(encoding="utf-8")) or {}
        except Exception:  # noqa: BLE001 - a bad map file is not fatal
            mapping = {}
        name = (mapping.get("expo") or map_path.stem).strip() or map_path.stem
        out.append((map_path.stem.lower(), name))
    return out


def upgrade() -> None:
    conn = op.get_bind()
    now = datetime.now(UTC).replace(tzinfo=None)  # naive UTC (s4.1)
    for _stem, name in _expo_rows():
        exists = conn.execute(
            sa.text("SELECT 1 FROM expo WHERE lower(name) = lower(:name)"),
            {"name": name},
        ).first()
        if exists:
            continue
        conn.execute(
            sa.text("INSERT INTO expo (name, status, created_at) "
                    "VALUES (:name, 'unknown', :now)"),
            {"name": name, "now": now},
        )


def downgrade() -> None:
    # Remove exactly what upgrade seeded: the seeded names, untouched
    # (status='unknown', no URL, not linked to a source).
    conn = op.get_bind()
    names = [name for _stem, name in _expo_rows()]
    if not names:
        return
    binds = {f"n{i}": name.lower() for i, name in enumerate(names)}
    placeholders = ", ".join(f":n{i}" for i in range(len(names)))
    conn.execute(sa.text(
        "DELETE FROM expo WHERE status = 'unknown' AND website IS NULL "
        "AND source_id IS NULL AND lower(name) IN "
        f"({placeholders})"
    ).bindparams(**binds))
