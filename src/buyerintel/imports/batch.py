"""Import batches: staging, preparation and the IMPORT_FILE job (04_M9 s9.1,
task M9.2.4).

`create_batch` copies the user's file to `data/imports/<sha256-prefix>_<safe-name>`
(base name only, path separators rejected) and creates the `import_batch`
row. `prepare_import` reads and detects (9.2/9.3) and stores the per-part
mapping plus confidence on the batch. `run_import_batch` converts rows (9.4)
and calls `intake_rows` in chunks of 500 with a commit per chunk, resuming
from `batch.rows_done`. The registered `IMPORT_FILE` handler runs a batch by
id; a missing batch raises ValueError (dead-letter, s6.2).
"""

from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass
from pathlib import Path

from buyerintel.imports.detect import MappingProposal, detect_columns
from buyerintel.imports.reader import SheetPart, read_file
from buyerintel.intake.config import IntakeConfig, load_intake_config
from buyerintel.intake.core import IntakeRow, intake_rows
from buyerintel.pipeline.registry import register
from buyerintel.timeutil import utcnow

CHUNK_ROWS = 500  # s9.1.4: intake in chunks of 500


@dataclass
class BatchPreparation:
    batch: object
    parts: list[SheetPart]
    proposals: list[MappingProposal]

    @property
    def confidence(self) -> float:
        return min((p.confidence for p in self.proposals), default=0.0)

    @property
    def has_name(self) -> bool:
        return all(any(e.get("role") == "name" for e in p.columns.values()) for p in self.proposals)


def safe_name(filename: str) -> str:
    """Use only the base name (s9.1.1); reject what cannot be reduced to a
    safe one (empty, '.'/'..', trailing separator)."""
    name = Path(filename).name
    if not name or name in {".", ".."} or "/" in name or "\\" in name:
        raise ValueError(f"{filename!r}: pass a plain file name (no path separators)")
    return name


def _imports_dir(data_dir: Path | None) -> Path:
    if data_dir is not None:
        return Path(data_dir)
    from buyerintel.config import load_settings

    return load_settings().data_dir / "imports"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def create_batch(
    session, file_path: Path, *, data_dir: Path | None = None, label: str | None = None
):
    """Stage the file and create the `import_batch` row (s9.1.1)."""
    from buyerintel.db.models import ImportBatch

    file_path = Path(file_path)
    name = safe_name(file_path.name)
    digest = _sha256(file_path)
    target_dir = _imports_dir(data_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{digest[:12]}_{name}"
    if not target.exists():
        shutil.copy2(file_path, target)
    batch = ImportBatch(filename=name, sha256=digest, status="parsed", label=label)
    session.add(batch)
    session.flush()
    return batch


def _part_mapping(proposal: MappingProposal) -> dict:
    """The stored per-part mapping: s9.3.9 columns + unmapped + warnings."""
    stored = proposal.to_storage()
    return {
        "columns": {k: v for k, v in stored.items() if isinstance(v, dict)},
        "unmapped": list(stored.get("unmapped") or []),
        "warnings": list(stored.get("warnings") or []),
        "confidence": proposal.confidence,
    }


def prepare_import(
    session,
    file_path: Path,
    *,
    data_dir: Path | None = None,
    label: str | None = None,
    sheet: str | None = None,
    config: IntakeConfig | None = None,
    llm=None,
) -> BatchPreparation:
    """Create the batch, read + detect, store the mapping (s9.1.1-9.1.3)."""

    config = config or load_intake_config()
    batch = create_batch(session, file_path, data_dir=data_dir, label=label)
    parts = read_file(Path(file_path))
    if sheet is not None:
        parts = [p for p in parts if p.sheet == sheet]
    proposals = [detect_columns(p, config=config, llm=llm) for p in parts]
    batch.sheet = parts[0].sheet if parts else None
    batch.header_row = parts[0].header_row if parts else None
    batch.row_count = sum(len(p.rows) for p in parts)
    batch.mapping = {
        "parts": [
            {
                "sheet": p.sheet,
                "header_row": p.header_row,
                "label": p.label,
                "mapping": _part_mapping(pr),
            }
            for p, pr in zip(parts, proposals, strict=False)
        ],
    }
    session.flush()
    return BatchPreparation(batch=batch, parts=parts, proposals=proposals)


def _rows_for_part(part: SheetPart, mapping: dict):
    from buyerintel.imports.rows import rows_from_part

    result = rows_from_part(part, mapping)
    return result.rows, result.errors


def _batch_path(batch, data_dir: Path | None = None) -> Path:
    """The staged file for a batch (data/imports/<sha12>_<name>)."""
    return _imports_dir(data_dir) / f"{batch.sha256[:12]}_{batch.filename}"


def run_import_batch(
    session,
    batch,
    *,
    expo: tuple[str, int | None] | None = None,
    config: IntakeConfig | None = None,
    enqueue: bool = True,
    chunk_size: int = CHUNK_ROWS,
    data_dir: Path | None = None,
) -> dict:
    """Convert and intake the batch's file in chunks (s9.1.4).

    Commits after every chunk; a failure keeps earlier chunks and a re-run
    resumes from `batch.rows_done`.
    """
    config = config or load_intake_config()
    path = _batch_path(batch, data_dir)
    parts = read_file(path)
    stored = {p["sheet"]: p["mapping"] for p in (batch.mapping or {}).get("parts", [])}

    rows: list[IntakeRow] = []
    conversion_errors: list[dict] = []
    for part in parts:
        mapping = stored.get(part.sheet)
        if mapping is None:
            continue  # sheet added after preparation
        part_rows, part_errors = _rows_for_part(part, mapping)
        rows.extend(part_rows)
        conversion_errors.extend(part_errors)

    totals = {"created": 0, "merged": 0, "skipped": 0, "errors": 0, "enqueued": 0}
    richness: dict[str, int] = {}
    intake_errors: list[dict] = []

    batch.status = "running"
    session.commit()
    start = min(batch.rows_done or 0, len(rows))
    try:
        for chunk_start in range(start, len(rows), chunk_size):
            chunk = rows[chunk_start : chunk_start + chunk_size]
            result = intake_rows(
                session,
                chunk,
                source=f"csv:{batch.filename}",
                door="C",
                batch_id=batch.id,
                expo=expo,
                enqueue=enqueue,
            )
            totals["created"] += len(result.created)
            totals["merged"] += len(result.merged)
            totals["skipped"] += result.skipped
            totals["errors"] += len(result.errors)
            totals["enqueued"] += result.enqueued
            for role, count in result.richness.items():
                richness[role] = richness.get(role, 0) + count
            intake_errors.extend(result.errors)
            batch.rows_done = (batch.rows_done or 0) + len(chunk)
            batch.rows_new = totals["created"]
            batch.rows_merged = totals["merged"]
            batch.rows_skipped = totals["skipped"]
            batch.rows_error = totals["errors"]
            batch.richness_counts = richness
            session.commit()  # s9.1.4: commit per chunk
    except Exception:
        batch.status = "failed"
        batch.finished_at = utcnow()
        session.commit()
        raise

    batch.status = "done"
    batch.finished_at = utcnow()
    errors = (conversion_errors + intake_errors)[:50]  # s9.1.5: first 50
    batch.error_rows = errors
    session.commit()
    return {**totals, "rows": len(rows), "resumed_from": start}


@register("IMPORT_FILE")
def run_import_file(session, item):
    """The IMPORT_FILE job (s6.2): run the batch by id; payload {}.

    An optional payload expo_name/expo_year (the Import page's optional
    inputs, s10.4 page 4) is passed through to the intake."""
    from buyerintel.db.models import ImportBatch
    from buyerintel.pipeline.worker import JobOutcome

    batch_id = item.entity_id
    if batch_id is None:
        batch_id = (item.payload or {}).get("batch_id")
    if batch_id is None:
        raise ValueError("IMPORT_FILE needs entity_id or payload.batch_id")
    batch = session.get(ImportBatch, batch_id)
    if batch is None:
        raise ValueError(f"import batch {batch_id} not found")
    payload = item.payload or {}
    expo_name = payload.get("expo_name")
    expo_year = payload.get("expo_year")
    expo = (expo_name, expo_year) if expo_name else None
    result = run_import_batch(session, batch, expo=expo)
    return JobOutcome(result=result)
