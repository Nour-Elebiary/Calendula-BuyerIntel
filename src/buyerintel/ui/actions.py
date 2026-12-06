"""UI actions (04_M9 s10.2, task M9.6.2).

ALL database writes and job enqueues triggered by UI buttons go through
this module - page files contain no SQL (s10.5). Every action is
self-contained: it opens its own `ui_session()` (audit installed,
audit_source='ui' - the B3 fix), commits on success, rolls back on
failure, and always clears the query cache afterwards (s10.5: after a
write call queries.clear_all()).

NOTE: enqueue-only actions leave NO audit_log rows by design - s4.1
excludes work_item (high-volume log) from auditing; the enqueue result
is visible in the queue itself. Writes on tracked tables (sources,
companies, views) carry the UI audit trail.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from sqlalchemy import select

from buyerintel.db.models import Source, WorkItem
from buyerintel.pipeline.queue import enqueue
from buyerintel.ui.queries import clear_all
from buyerintel.ui.session import ui_session

T = TypeVar("T")

# the WorkItem status vocabulary (models.py); only these are retryable
RETRYABLE_STATUSES = ("failed", "dead")
CANCELLABLE_STATUSES = ("queued",)


def _run[T](write_fn: Callable[[Any], T]) -> T:
    """One action = one session = one commit = one cache clear."""
    session = ui_session()
    try:
        result = write_fn(session)
        session.commit()
        return result
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
        clear_all()


# ---------------------------------------------------------------- enqueue


def enqueue_job(
    job_type: str,
    *,
    entity_type: str | None = None,
    entity_id: int | None = None,
    payload: dict | None = None,
    priority: int = 50,
    dedupe_key: str | None = None,
    parent_id: int | None = None,
) -> int | None:
    """Enqueue one work item from a button (Probe now, Mine now, Run, ...).
    Returns the item id, or None for a duplicate active item."""
    return _run(
        lambda s: enqueue(
            s,
            job_type,
            entity_type=entity_type,
            entity_id=entity_id,
            payload=payload,
            priority=priority,
            dedupe_key=dedupe_key,
            parent_id=parent_id,
        )
    )


# ----------------------------------------------------------- work items


def retry_item(item_id: int | None) -> bool:
    """Re-queue a failed or dead work item (System page, s10.4). Running
    or finished items are not retryable."""
    if item_id is None:
        raise ValueError("retry_item: item_id is required")

    def run(session) -> bool:
        item = session.get(WorkItem, item_id)
        if item is None or item.status not in RETRYABLE_STATUSES:
            return False
        item.status = "queued"
        item.run_after = None
        return True

    return _run(run)


def cancel_item(item_id: int | None) -> bool:
    """Cancel a queued work item (System page, s10.4); running items keep
    running (the worker owns their transaction), finished items are
    history."""
    if item_id is None:
        raise ValueError("cancel_item: item_id is required")

    def run(session) -> bool:
        item = session.get(WorkItem, item_id)
        if item is None or item.status not in CANCELLABLE_STATUSES:
            return False
        item.status = "cancelled"
        return True

    return _run(run)


# --------------------------------------------------------------- sources


SOURCE_STATUSES = ("new", "unknown", "active", "dormant", "failing", "disabled")


def set_source_status(source_id: int, status: str) -> bool:
    """Set a source's status from a button (Disable / re-enable, s10.4)."""
    if status not in SOURCE_STATUSES:
        raise ValueError(
            f"set_source_status: status must be one of {SOURCE_STATUSES}, got {status!r}"
        )

    def run(session) -> bool:
        source = session.get(Source, source_id)
        if source is None:
            return False
        source.status = status
        return True

    return _run(run)


# ------------------------------------------------------- worker (s10.4)

WORK_ARGS = ["work", "--max-idle", "30"]  # 'Process queue now' (s10.4)


def _spawn(args: list[str]):
    """Start `buyerintel <args>` as a subprocess (seam; tests replace)."""
    import shutil
    import subprocess
    import sys

    exe = shutil.which("buyerintel") or [sys.executable, "-m", "buyerintel"]
    argv = ([exe] if isinstance(exe, str) else list(exe)) + args
    return subprocess.Popen(argv, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _kill_pid(pid: int) -> None:
    """Terminate one pid cross-platform (seam; tests replace)."""
    import os
    import signal
    import subprocess

    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    else:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass


def start_worker() -> int | None:
    """'Process queue now' (s10.4): start `buyerintel work --max-idle 30`
    as a subprocess and record its PID in worker_heartbeat. Returns the
    pid, or None when the spawn failed (the error is shown, not hidden)."""
    from datetime import UTC, datetime

    from buyerintel.db.models import WorkerHeartbeat

    try:
        proc = _spawn(WORK_ARGS)
    except Exception:
        return None
    pid = proc.pid

    def run(session) -> int:
        session.add(
            WorkerHeartbeat(
                worker_id=f"ui-{pid}",
                pid=pid,
                started_at=datetime.now(UTC),
                last_beat_at=datetime.now(UTC),
                current_job=None,
            )
        )
        return pid

    return _run(run)


def stop_worker(worker_id: str) -> bool:
    """'Stop' (s10.4): kill the recorded PID and clear the heartbeat row."""

    def run(session) -> bool:
        from buyerintel.db.models import WorkerHeartbeat

        row = session.get(WorkerHeartbeat, worker_id)
        if row is None:
            return False
        _kill_pid(row.pid)
        session.delete(row)
        return True

    return _run(run)


# ----------------------------------------------- import (Door C, s10.4.4)

# the preview's row cap: prediction + matching run on the first N rows of
# each part so the upload stays inside the 2-second script rule (s10.1);
# the exact counts come from the batch result card after the job runs.
PREVIEW_ROWS_CAP = 2000

# the full s9.3 role vocabulary for the mapping table's dropdown
IMPORT_ROLES = tuple(sorted(__import__("buyerintel.imports.detect", fromlist=["ROLES"]).ROLES)) + (
    "ignore",
)


def stage_upload(data: bytes, filename: str, *, label: str | None = None) -> dict:
    """Stage an uploaded file and build the s10.4 preview (the page stores
    it in st.session_state).

    Creates the `import_batch` row (status 'parsed', audited source 'ui')
    via `imports.batch.prepare_import`, converts the first
    PREVIEW_ROWS_CAP rows per part and returns the preview dict:
    parts with sheet/label/header row/columns (role, confidence, method,
    three sample values), the predicted richness distribution, the
    canonical-name/domain pairs for the existing-match query, the title
    notes for the expo prefill, and the auto-confirm verdict (s9.1.3).
    """
    import shutil
    import tempfile
    from pathlib import Path

    from buyerintel.imports.batch import prepare_import
    from buyerintel.imports.detect import memo_signature
    from buyerintel.imports.rows import predict_richness, rows_from_part
    from buyerintel.intake.config import load_intake_config
    from buyerintel.intake.normalize import normalize_row

    def run(session) -> dict:
        # keep the ORIGINAL name: create_batch stages <sha12>_<name> from
        # file_path.name, so the temp file must carry it (a bare mkstemp
        # name would end up as the batch's filename)
        workdir = Path(tempfile.mkdtemp())
        tmp = workdir / Path(filename).name
        try:
            tmp.write_bytes(data)
            prep = prepare_import(session, tmp, label=label)
            config = load_intake_config()
            parts = []
            all_names: list[str] = []
            all_domains: list[str] = []
            notes: list[str] = []
            for part, proposal in zip(prep.parts, prep.proposals, strict=False):
                result = rows_from_part(part, proposal)
                capped = result.rows[:PREVIEW_ROWS_CAP]
                for row in capped:
                    normalized = normalize_row(row, config=config)
                    all_names.append(normalized.canonical_name)
                    all_domains.append(normalized.domain)
                if part.notes:
                    # the reader keeps the title rows as ONE string
                    notes.append(str(part.notes))
                columns = []
                for header in part.header:
                    entry = proposal.columns.get(header)
                    samples = [
                        r[str(header)].strip() for r in _sample_rows(part, header) if r[str(header)]
                    ][:3]
                    columns.append(
                        {
                            "column": header,
                            "role": (entry or {}).get("role", "unmapped"),
                            "confidence": round((entry or {}).get("score", 0.0), 2),
                            "method": (entry or {}).get("method", ""),
                            "sample 1": samples[0] if len(samples) > 0 else "",
                            "sample 2": samples[1] if len(samples) > 1 else "",
                            "sample 3": samples[2] if len(samples) > 2 else "",
                        }
                    )
                parts.append(
                    {
                        "sheet": part.sheet,
                        "label": part.label,
                        "header_row": part.header_row,
                        "headers": list(part.header),
                        "columns": columns,
                        "unmapped": list(proposal.unmapped),
                        "warnings": list(proposal.warnings),
                        "signature": proposal.signature,
                        "row_count": len(part.rows),
                        "conversion_errors": len(result.errors),
                        "richness": predict_richness(capped),
                        "richness_capped": len(result.rows) > PREVIEW_ROWS_CAP,
                    }
                )
            signature = memo_signature([h for p in prep.parts for h in p.header])
            return {
                "batch_id": prep.batch.id,
                "filename": filename,
                "label": label,
                "confidence": round(prep.confidence, 2),
                "auto_confirm": prep.confidence >= config.import_config.auto_confirm_threshold
                and prep.has_name,
                "parts": parts,
                "names": all_names,
                "domains": all_domains,
                "signature": signature,
                "notes": notes,
            }
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    return _run(run)


def _sample_rows(part, header: str) -> list[dict]:
    """Up to 3 rows with a non-empty cell in this column (for the preview
    table's sample values)."""
    rows = []
    for row in part.rows:
        value = (row.get(header) or "").strip() if isinstance(row, dict) else ""
        if value:
            rows.append(row)
        if len(rows) >= 3:
            break
    return rows


def _apply_roles(session, preview: dict, roles_by_sheet: dict[str, dict[str, str]]):
    """The edited roles merged into the batch's stored mapping on the
    CALLER's session (start_import uses this before enqueueing)."""
    from buyerintel.db.models import ImportBatch

    batch = session.get(ImportBatch, preview["batch_id"])
    if batch is None:
        return None
    mapping = dict(batch.mapping or {})
    parts = []
    for part in mapping.get("parts", []):
        part = dict(part)
        overrides = (roles_by_sheet or {}).get(part.get("sheet") or "")
        stored = dict(part.get("mapping") or {})
        if overrides:
            columns = dict(stored.get("columns") or {})
            for column, role in overrides.items():
                entry = dict(columns.get(column) or {})
                if entry.get("role") != role:
                    entry = {
                        "role": role,
                        "score": entry.get("score", 0.0),
                        "method": "manual",
                    }
                columns[column] = entry
            stored["columns"] = columns
        part["mapping"] = stored
        parts.append(part)
    mapping["parts"] = parts
    batch.mapping = mapping
    return batch


def start_import(
    preview: dict,
    roles_by_sheet: dict[str, dict[str, str]],
    *,
    expo_name: str | None = None,
    expo_year: int | None = None,
) -> int | None:
    """The Import button (s10.4 page 4): apply the edited roles to the
    batch mapping and enqueue IMPORT_FILE (the heavy intake is a job,
    s10.1). Returns the work-item id, or None for a duplicate."""
    payload: dict = {"batch_id": preview["batch_id"]}
    if expo_name:
        payload["expo_name"] = expo_name
    if expo_year:
        payload["expo_year"] = expo_year

    def run(session) -> int | None:
        from buyerintel.pipeline.queue import enqueue

        _apply_roles(session, preview, roles_by_sheet)
        return enqueue(
            session,
            "IMPORT_FILE",
            entity_type="import_batch",
            entity_id=preview["batch_id"],
            payload=payload,
            dedupe_key=f"import_batch:{preview['batch_id']}",
        )

    return _run(run)


def save_mapping(preview: dict, roles_by_sheet: dict[str, dict[str, str]]) -> bool:
    """The 'Save mapping' button: store the (edited) per-part mapping in
    the memo under its signature (s9.3.7, times_used += 1)."""
    from buyerintel.imports.detect import save_memo

    def run(session) -> bool:
        from buyerintel.db.models import ImportBatch

        batch = session.get(ImportBatch, preview["batch_id"])
        if batch is None:
            return False
        parts = (batch.mapping or {}).get("parts", [])
        for part in parts:
            sheet = part.get("sheet") or ""
            overrides = (roles_by_sheet or {}).get(sheet)
            if overrides is None:
                continue
            stored = dict(part.get("mapping") or {})
            columns = dict(stored.get("columns") or {})
            for column, role in overrides.items():
                entry = dict(columns.get(column) or {})
                if entry.get("role") != role:
                    entry = {"role": role, "score": entry.get("score", 0.0), "method": "manual"}
                columns[column] = entry
            stored["columns"] = columns
            save_memo(session, part.get("signature") or preview["signature"], stored)
        return True

    return _run(run)


def add_sources(urls: list[str]) -> dict[str, int]:
    """'Add sources' (s10.4 page 2): one `upsert_source` per URL. The
    second call for the same URL fills only empty fields - duplicates are
    not new rows. Returns {added, existing, invalid} counts."""
    from buyerintel.sources.registry import upsert_source

    def run(session) -> dict[str, int]:
        added = existing = invalid = 0
        for url in urls:
            url = (url or "").strip()
            if not url:
                continue
            if "://" not in url and "." not in url:
                invalid += 1
                continue
            before = session.scalars(select(Source.id).where(Source.url == url)).first()
            upsert_source(session, url, discovered_via="manual")
            if before is None:
                added += 1
            else:
                existing += 1
        return {"added": added, "existing": existing, "invalid": invalid}

    return _run(run)


# ------------------------------------------------ search (Door B, s10.4.3)

SELFTEST_ARGS = ["search-selftest"]


def run_selftest() -> int | None:
    """'Self-test' (s10.4 page 3): run `buyerintel search-selftest` as a
    subprocess (one fixed harmless query per enabled engine, writing a
    search_run each; NETWORK - never in the page thread). Returns the
    pid, or None when the spawn failed."""
    try:
        return _spawn(SELFTEST_ARGS).pid
    except Exception:
        return None


# ------------------------------------------------- the SUNAT page (M10.9.27)

def run_sunat_availability() -> int | None:
    """'Run availability sweep': the full-catalog sweep as a subprocess
    (the ~1,300-consulta pass is ~an hour of polite network work -
    NEVER in the page thread). Writes data/sunat_availability.json/.md;
    the page's map refreshes when it lands. Returns the pid, or None
    when the spawn failed."""
    try:
        return _spawn(["sunat-availability", "--months", "61",
                       "--all"]).pid
    except Exception:
        return None


def pull_sunat_leads(partida: str, fec_inicio: str, fec_fin: str,
                     grupo: str = "1") -> dict:
    """'Pull leads': the tc=5 leads pull (M10.9.25) - ONE consulta, the
    library call in the action (the established _run pattern; the
    match-or-create is idempotent, a non-results state creates
    NOTHING)."""
    from buyerintel.shipments.sunat_leads import sunat_leads as leads

    def run(session) -> dict:
        out = leads(session, partida=partida, fec_inicio=fec_inicio,
                    fec_fin=fec_fin, grupo=grupo)
        session.commit()
        return out

    return _run(run)


def enqueue_maps_autoplan() -> str | None:
    """'Fill the Maps plan now' (the Search page, M10.9.27): the sched
    maps_autoplan task (the nightly auto plan - the countries, the
    tiles, the refresh-window skip, the nightly cap) run once in the
    action's session. Returns the task's summary, or None on failure
    (shown, not hidden)."""
    from buyerintel.sched.tasks import maps_autoplan

    def run(session) -> str:
        return maps_autoplan(session)

    try:
        return _run(run)
    except Exception:
        return None


# -------------------------------------------------- the Access tab (9.2)

def _enqueue_access(job_type: str, *, payload: dict | None = None,
                    priority: int = 20) -> int | None:
    """One ACCESS_* job from an Access-tab button (13.3: 'each
    enqueuing its job'). Enqueue-only (the handlers land in M10.9.3;
    the established enqueue-only pattern)."""
    return enqueue_job(job_type, payload=payload, priority=priority)


def enqueue_access_selftest() -> int | None:
    """'Run self-test' (13.3): the ACCESS_SELFTEST job with payload
    {engines: true} (13.2's spec - the engines' probes are network
    work, always a job)."""
    return _enqueue_access("ACCESS_SELFTEST", payload={"engines": True})


def retest_proxies() -> int | None:
    """'Re-test proxies' (13.3): the PROXY_HEALTH job (13.2)."""
    return _enqueue_access("PROXY_HEALTH")


def refresh_public_proxies() -> int | None:
    """'Refresh public proxies' (13.3): the PROXY_REFRESH job (13.2)."""
    return _enqueue_access("PROXY_REFRESH")


def enqueue_maps_plan(*, country: str, city: str | None,
                      keyword: str) -> int | None:
    """The Search page's Maps purpose (13.3): one MAPS_PLAN job with
    the payload of M10.8.5's spec ({country, keywords?, min_pop?,
    grid?}) plus the city the picker chose. Enqueue-only - the
    MAPS_PLAN/MAPS_SEARCH handlers land in M10.8.5/M10.9.3."""
    payload: dict = {"country": country, "keywords": [keyword]}
    if city:
        payload["city"] = city
    return enqueue_job("MAPS_PLAN", payload=payload, priority=20,
                       dedupe_key=f"maps:{country}:{city}:{keyword}")


def enqueue_queries(plan: list[dict]) -> dict[str, int]:
    """The Search page's 'Run' (s10.4 page 3): one SEARCH_RUN per plan
    entry {query, engines?, country?, language?, query_type?}. Each job
    carries a content dedupe key, so double-clicks (or a re-run of the
    same plan while jobs are active) do not duplicate. Returns
    {enqueued, duplicates}."""
    import hashlib

    def run(session) -> dict[str, int]:
        enqueued = duplicates = 0
        for entry in plan:
            payload = {
                "query": entry["query"],
                "query_type": entry.get("query_type") or "general",
            }
            for key in ("engines", "country", "language"):
                if entry.get(key):
                    payload[key] = entry[key]
            digest = hashlib.sha256(
                repr(sorted(payload.items(), key=lambda kv: kv[0])).encode("utf-8")
            ).hexdigest()[:16]
            item = enqueue(
                session,
                "SEARCH_RUN",
                payload=payload,
                priority=60,
                dedupe_key=f"search:{digest}",
            )
            if item is None:
                duplicates += 1
            else:
                enqueued += 1
        return {"enqueued": enqueued, "duplicates": duplicates}

    return _run(run)


# -------------------------------------------------- companies (s10.4.5)


def save_view(name: str, filters: dict) -> int | None:
    """Save a Companies-page view into ui_view (s10.4 page 5; the write
    is audited with source 'ui')."""
    from buyerintel.db.models import UiView

    def run(session) -> int:
        view = UiView(name=name, filters=dict(filters or {}))
        session.add(view)
        session.flush()
        return view.id

    return _run(run)


def reenrich(company_id: int | None) -> int | None:
    """'Re-run' (s10.4 page 5, the Pipeline tab): enqueue ENRICH_LIGHT
    for the company. Uses the intake dedupe key company:<id>, so a
    company with an active enrichment is not queued twice."""
    if company_id is None:
        raise ValueError("reenrich: company_id is required")
    return _run(
        lambda s: enqueue(
            s,
            "ENRICH_LIGHT",
            entity_type="company",
            entity_id=company_id,
            priority=60,
            dedupe_key=f"company:{company_id}",
        )
    )


# ------------------------------------------ outreach (s10.4 page 7)

# the outcome DROPDOWN (the spec's page-7 change: outcome is a dropdown,
# not free text). The legacy caption's own examples + 'other'.
OUTCOME_OPTIONS = ("sent", "replied", "no_reply", "bounced", "other")


def log_outreach(
    company_id: int | None,
    *,
    channel: str,
    direction: str = "out",
    outcome: str | None = None,
    subject: str | None = None,
    notes: str | None = None,
) -> int | None:
    """Log an OutreachEvent from the Outreach page's form (the event's
    channel/outcome are the dropdowns' values)."""
    if company_id is None:
        raise ValueError("log_outreach: company_id is required")
    from buyerintel.crm.outreach import log_outreach as _log

    def run(session) -> int:
        event = _log(
            session,
            company_id=company_id,
            channel=channel,
            direction=direction,
            outcome=outcome or None,
            subject=subject or None,
            notes=notes or None,
        )
        session.flush()
        return event.id

    return _run(run)


def log_quote(
    company_id: int | None,
    *,
    price: float,
    currency: str = "USD",
    incoterm: str = "FOB",
    qty: float | None = None,
) -> int | None:
    """Log a Quote from the Outreach page's form."""
    if company_id is None:
        raise ValueError("log_quote: company_id is required")
    from buyerintel.crm.quotes import log_quote as _log

    def run(session) -> int:
        quote = _log(
            session,
            company_id=company_id,
            price=price,
            currency=currency,
            incoterm=incoterm,
            qty=qty or None,
        )
        session.flush()
        return quote.id

    return _run(run)


def offer_sample(company_id: int | None) -> int | None:
    """Log a sample offer with the fixed SAMPLE_TERMS."""
    if company_id is None:
        raise ValueError("offer_sample: company_id is required")
    from buyerintel.crm.samples import offer_sample as _offer

    def run(session) -> int:
        sample = _offer(session, company_id=company_id)
        session.flush()
        return sample.id

    return _run(run)


def set_sample_status(sample_id: int | None, status: str) -> bool:
    """Apply a samples-table st.data_editor status edit. False (no
    exception) for an unknown sample id or an unknown status."""
    if sample_id is None:
        return False
    from buyerintel.crm.samples import set_status

    def run(session) -> bool:
        set_status(session, sample_id, status)
        return True

    try:
        return _run(run)
    except (LookupError, ValueError):
        return False


# ------------------------------------------------ system (s10.4 page 9)


def pause_job(job_id: str) -> bool:
    """Disable a scheduler job (the System page's Scheduler tab).
    False (no exception) for an unknown job id."""
    from buyerintel.sched.runner import pause

    def run(session) -> bool:
        pause(session, job_id)
        return True

    try:
        return _run(run)
    except LookupError:
        return False


def resume_job(job_id: str) -> bool:
    """Re-enable a scheduler job. False for an unknown job id."""
    from buyerintel.sched.runner import resume

    def run(session) -> bool:
        resume(session, job_id)
        return True

    try:
        return _run(run)
    except LookupError:
        return False


def backup_now(backups_dir=None) -> str | None:
    """'Back up now' (s10.4 page 9): `sqlite3.Connection.backup` into
    data/backups/YYYYMMDD-HHMM.db, keep the newest 14 (the scheduler's
    nightly backup job is M9.7.2). Returns the target path, or None on
    failure."""
    from buyerintel.config import load_settings
    from buyerintel.db.engine import backup_database

    try:
        target = backup_database(load_settings().db_url, backups_dir=backups_dir, keep=14)
    except Exception:
        return None
    return str(target)


CANARY_ARGS = ["canary", "--offline"]


def run_canary() -> int | None:
    """The System page's 'Run canary' (s10.4 page 9): run `buyerintel
    canary --offline` as a subprocess (every recipe vs its fixture - no
    network; the report lands in data/canary.json for the tab to list).
    Returns the pid, or None when the spawn failed."""
    try:
        return _spawn(CANARY_ARGS).pid
    except Exception:
        return None
