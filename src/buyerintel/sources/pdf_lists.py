"""The PDF-list harvester (M10.9.11.3, the owner's adoption): companies
publish exhibitor catalogs, member lists and trade directories as PDFs
constantly - this kind downloads one through the egress plumbing,
extracts the text and tables (pdfplumber, MIT - lazy import, missing =
an honest error), and harvests the COMPANY NAMES from the table
column into the Company table (the shipments importer's
match-or-create, so re-runs dedupe; the tag records the source).

The extraction surface is verified on the captured fixture
(tests/fixtures/pdf/pdf-test.pdf, fetched live 2026-12-04): pages,
extract_text(), extract_tables().

A7: no network - the fixture is a local file; the fetch is faked in
the harvest tests.
"""

from __future__ import annotations

import io
import logging

log = logging.getLogger(__name__)


def _import_pdfplumber():
    """The lazy import seam (monkeypatched in the tests)."""
    import pdfplumber

    return pdfplumber


def extract_pdf(data: bytes) -> dict:
    """One PDF's bytes -> {pages, text, tables, errors}. A missing
    package or a corrupt file is an honest error entry, never a
    crash."""
    out: dict = {"pages": 0, "text": "", "tables": [], "errors": []}
    try:
        pdfplumber = _import_pdfplumber()
    except ImportError:
        out["errors"].append("pdfplumber not installed (the pdf-lists "
                             "extra)")
        return out
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            out["pages"] = len(pdf.pages)
            texts, tables = [], []
            for page in pdf.pages:
                texts.append(page.extract_text() or "")
                for table in page.extract_tables() or []:
                    tables.append(table)
            out["text"] = "\n".join(texts)
            out["tables"] = tables
    except Exception as exc:  # noqa: BLE001 - corrupt/encrypted PDF
        out["errors"].append(f"extract: {str(exc)[:120]}")
    return out


def _clean_name(cell) -> str:
    if cell is None:
        return ""
    return " ".join(str(cell).split())


def _is_nameish(value: str) -> bool:
    """A candidate company name: long enough, not a number, not a
    lone symbol row."""
    if len(value) < 3 or len(value) > 120:
        return False
    if value.replace(".", "").replace(",", "").isdigit():
        return False
    return any(ch.isalpha() for ch in value)


def harvest_pdf_list(session, url: str, *, column: int = 0,
                     max_companies: int = 200, fetch=None) -> dict:
    """One PDF list -> the Company table. `column` picks the table
    column the company names live in (per-PDF recipes refine it later;
    0 is the common first column). Returns {pages, rows_seen,
    created, matched, errors} - created + matched are the honest
    counts."""
    from buyerintel.shipments.csv_import import match_or_create_company

    fetch = fetch or _default_fetch
    out: dict = {"pages": 0, "rows_seen": 0, "created": 0, "matched": 0,
                 "errors": []}
    try:
        data = fetch(url)
    except Exception as exc:  # noqa: BLE001 - honest, recorded
        out["errors"].append(f"fetch {url}: {str(exc)[:120]}")
        return out
    if isinstance(data, str):
        data = data.encode("utf-8")
    doc = extract_pdf(data)
    out["pages"] = doc["pages"]
    out["errors"].extend(doc["errors"])
    if doc["errors"] and not doc["tables"]:
        return out
    seen: set[str] = set()
    for table in doc["tables"]:
        for row in table:
            if column >= len(row or ()):
                continue
            name = _clean_name((row or [])[column])
            if not _is_nameish(name) or name.casefold() in seen:
                continue
            seen.add(name.casefold())
            out["rows_seen"] += 1
            if out["created"] + out["matched"] >= max_companies:
                break
            _company, created = match_or_create_company(session, name)
            if created:
                out["created"] += 1
            else:
                out["matched"] += 1
        if out["created"] + out["matched"] >= max_companies:
            break
    session.flush()
    return out


def _default_fetch(url: str) -> bytes:
    from buyerintel.market.common import polite_get

    return polite_get(url).content
