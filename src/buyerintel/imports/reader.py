"""File reader for Door C (04_M9 s9.2, task M9.2.1).

Reads .csv/.tsv/.txt (delimited) and .xlsx/.xlsm into `SheetPart`s - one per
sheet whose header detection succeeds - with the exact header-row detection
algorithm of s9.2. Hyperlink recovery: read-only mode hides hyperlinks
(probed on openpyxl 3.1.5), so every sheet is reopened in normal mode to
check the first 20 rows; a column with hyperlinks there contributes its
targets as {row, column} -> url next to the cell text.

Text files reuse `textio.py`'s encoding ladder and delimiter sniffing but
read raw rows (list of lists) because the header row is not known yet.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

from buyerintel.textio import read_text_any, sniff_delimiter

MAX_FILE_BYTES = 100 * 1024 * 1024  # s9.2: refuse over 100 MB
MAX_ROWS = 500_000  # s9.2: or 500,000 rows

HEADER_MIN_SCORE = 0.6  # s9.2: the best row wins at >= 0.6
JOIN_SCORE = 0.5  # s9.2: two-line header join threshold

_DELIMITED_SUFFIXES = {".csv", ".tsv", ".txt"}
_EXCEL_SUFFIXES = {".xlsx", ".xlsm"}

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
_NUMBER_RE = re.compile(r"^[+-]?[\d.,\s]+$")
_URL_RE = re.compile(r"^(https?://|www\.)|://", re.IGNORECASE)


@dataclass
class SheetPart:
    """One detected sheet/table of a file (s9.2)."""

    sheet: str  # sheet name; "" for delimited text
    label: str  # "<file>#<sheet>" or "<file>"
    header_row: int  # 1-based row in the original sheet
    header: list[str]
    rows: list[list[str]]
    notes: str | None = None  # title-row text above the header
    # (0-based index into rows, 0-based column index) -> hyperlink target
    hyperlinks: dict[tuple[int, int], str] = field(default_factory=dict)


# ------------------------------------------------------------------ guards


def _check_size(path: Path, max_bytes: int, max_rows: int) -> None:
    size = path.stat().st_size
    if size > max_bytes:
        raise ValueError(
            f"{path.name} is too large ({size / 1024 / 1024:.0f} MB); "
            f"the limit is {max_bytes // 1024 // 1024} MB"
        )
    if max_rows > MAX_ROWS:
        raise ValueError(f"row limit {max_rows} exceeds the supported maximum of {MAX_ROWS:,} rows")


# ------------------------------------------------------- header detection


def _is_number(value: str) -> bool:
    if not _NUMBER_RE.match(value) or not any(ch.isdigit() for ch in value):
        return False
    try:
        float(value.replace(" ", "").replace(",", "."))
    except ValueError:
        return False
    return True


def _is_email(value: str) -> bool:
    return bool(_EMAIL_RE.match(value))


def _is_url(value: str) -> bool:
    return bool(_URL_RE.match(value))


def _is_short(value: str) -> bool:
    """1 to 40 characters and no more than 4 words (s9.2)."""
    return 1 <= len(value) <= 40 and len(value.split()) <= 4


def _score_header_row(index: int, rows: list[list[str]]) -> float:
    """The s9.2 score for `rows[index]` as a header candidate."""
    row = rows[index]
    cells = [c.strip() for c in row if c and c.strip()]
    if not cells:
        return 0.0
    short_ratio = sum(1 for c in cells if _is_short(c)) / len(cells)
    text_ratio = sum(
        1 for c in cells if not _is_number(c) and not _is_email(c) and not _is_url(c)
    ) / len(cells)
    unique_ratio = len(set(cells)) / len(cells)

    following = rows[index + 1 : index + 21]
    widths = [len([c for c in r if c and c.strip()]) for r in following]
    widest = max(widths) if widths else 0
    width = len(cells) / widest if widest else 1.0
    below = rows[index + 1 : index + 11]
    if below:
        data_below = sum(
            1 for r in below if len([c for c in r if c and c.strip()]) >= 0.5 * width
        ) / len(below)
    else:
        data_below = 0.0

    return (
        0.30 * short_ratio
        + 0.25 * text_ratio
        + 0.15 * unique_ratio
        + 0.15 * min(width, 1.0)
        + 0.15 * data_below
    )


def _has_repeated_or_empty(row: list[str]) -> bool:
    cells = [c.strip() for c in row if c is not None]
    non_empty = [c for c in cells if c]
    return len(non_empty) != len(set(non_empty)) or len(non_empty) < len(cells)


def _dedupe_names(header: list[str]) -> list[str]:
    """Duplicate header names become Name, Name_2, Name_3 (s9.2)."""
    seen: dict[str, int] = {}
    result = []
    for name in header:
        name = name.strip() or "col"  # unnamed column keeps the
        # importer.py convention
        if name in seen:
            seen[name] += 1
            result.append(f"{name}_{seen[name]}")
        else:
            seen[name] = 1
            result.append(name)
    return result


def _trim(rows: list[list[str]]) -> tuple[list[list[str]], list[int]]:
    """Trim fully empty rows and columns; return (rows, kept column indices)."""
    non_empty_rows = [r for r in rows if any(c and c.strip() for c in r)]
    if not non_empty_rows:
        return [], []
    width = max(len(r) for r in non_empty_rows)
    padded = [r + [""] * (width - len(r)) for r in non_empty_rows]
    kept = [i for i in range(width) if any(r[i] and r[i].strip() for r in padded)]
    return [[r[i] for i in kept] for r in padded], kept


def detect_header(
    rows: list[list[str]],
) -> tuple[int, list[str], str | None, list[list[str]], list[int]] | None:
    """Find the header row (s9.2). Returns (header_row_1based, header, notes,
    data_rows, kept_column_indices) or None when no row reaches the 0.6
    threshold.

    Two-line headers: when the row ABOVE the best row also scores >= 0.5,
    has at least 2 non-empty cells and repeated or empty cells (a merged
    group header), the two rows are joined with a space - see the DECISIONS
    row for task M9.2.1 (the spec's "row below it" describes the
    group-header layout, where the group row sits above the detected
    header). A single-cell header must additionally look like a values
    column (majority of the data cells short) so prose cover pages are not
    detected as tables.
    """
    non_empty_indices = [i for i, r in enumerate(rows) if any(c and c.strip() for c in r)]
    if not non_empty_indices:
        return None
    candidates = non_empty_indices[:30]
    scored = [(_score_header_row(i, rows), i) for i in candidates]
    best_score, best = max(scored, key=lambda pair: (pair[0], -pair[1]))
    if best_score < HEADER_MIN_SCORE:
        return None

    # two-line headers with a merged group header above
    above = [i for i in non_empty_indices if i < best]
    join = False
    if above:
        upper = above[-1]
        upper_cells = [c for c in rows[upper] if c and c.strip()]
        if (
            len(upper_cells) >= 2
            and _score_header_row(upper, rows) >= JOIN_SCORE
            and _has_repeated_or_empty(rows[upper])
        ):
            join = True
            best = upper

    header_cells = [rows[best], rows[best + 1]] if join else [rows[best]]
    width = max(len(r) for r in header_cells)
    if join:
        merged = []
        upper, lower = rows[best], rows[best + 1]
        upper += [""] * (width - len(upper))
        lower += [""] * (width - len(lower))
        for top, low in zip(upper, lower, strict=False):
            top, low = (top or "").strip(), (low or "").strip()
            merged.append(f"{top} {low}".strip())
        header = merged
    else:
        header = [(c or "").strip() for c in rows[best]]
        header += [""] * (width - len(header))

    notes = (
        "; ".join(
            " ".join(c for c in rows[i] if c and c.strip()) for i in non_empty_indices if i < best
        )
        or None
    )

    # data rows: after the header; drop repeated header rows and re-trim
    data = [r + [""] * (width - len(r)) for r in rows[best + (2 if join else 1) :]]
    header_folded = [h.casefold() for h in header if h]
    data = [r for r in data if [c.casefold() for c in r if c and c.strip()] != header_folded]

    # single-cell "headers" must name a values column, not a prose cover page
    if len([h for h in header if h]) == 1:
        col = next(i for i, h in enumerate(header) if h)
        sample = [r[col] for r in data[:20] if r[col]]
        if sample and sum(1 for c in sample if _is_short(c)) < len(sample) / 2:
            return None

    # trim header + data together so their columns stay aligned
    combined, kept = _trim([header, *data])
    header, data = combined[0], combined[1:]
    return best + 1, _dedupe_names(header), notes, data, kept


def _reindex_column_map(kept: list[int]) -> dict[int, int]:
    """Old column index -> trimmed column index."""
    return {old: new for new, old in enumerate(kept)}


# ---------------------------------------------------------------- readers


def read_delimited(
    path: Path, *, max_bytes: int = MAX_FILE_BYTES, max_rows: int = MAX_ROWS
) -> list[SheetPart]:
    """Read a delimited text file (.csv/.tsv/.txt) as one part (s9.2).

    Uses textio's encoding ladder and delimiter sniffing; reads raw rows
    because the header row is not known yet.
    """
    _check_size(path, max_bytes, max_rows)
    text = read_text_any(path)
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    if len(lines) > max_rows:
        raise ValueError(f"{path.name} has {len(lines):,} rows; the limit is {max_rows:,}")
    delimiter = sniff_delimiter(lines[0])
    rows = [[cell.strip() for cell in row] for row in csv.reader(lines, delimiter=delimiter)]
    detected = detect_header(rows)
    if detected is None:
        return []
    header_row, header, notes, data, _kept = detected
    return [
        SheetPart(
            sheet="", label=path.name, header_row=header_row, header=header, rows=data, notes=notes
        )
    ]


def read_excel(
    path: Path, *, max_bytes: int = MAX_FILE_BYTES, max_rows: int = MAX_ROWS
) -> list[SheetPart]:
    """Read an .xlsx/.xlsm workbook: every visible sheet whose header
    detection succeeds becomes one part labelled `<file>#<sheet>` (s9.2)."""
    from openpyxl import load_workbook

    _check_size(path, max_bytes, max_rows)
    parts: list[SheetPart] = []
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet_rows: dict[str, list[list[str]]] = {}
        for sheet in wb.sheetnames:
            ws = wb[sheet]
            if ws.sheet_state != "visible":
                continue  # ignore hidden sheets
            rows: list[list[str]] = []
            for row in ws.iter_rows(values_only=True):
                if len(rows) > max_rows:
                    raise ValueError(f"{path.name}#{sheet} has more than {max_rows:,} rows")
                rows.append([str(v).strip() if v is not None else "" for v in row])
            sheet_rows[sheet] = rows
    finally:
        wb.close()

    # hyperlink recovery: read-only mode hides hyperlinks (probed), so each
    # sheet is reopened in normal mode and the first 20 rows checked
    wb_normal = load_workbook(path, read_only=False, data_only=True)
    try:
        for sheet, rows in sheet_rows.items():
            detected = detect_header(rows)
            if detected is None:
                continue  # e.g. a cover page
            header_row, header, notes, data, kept = detected
            links = _collect_hyperlinks(wb_normal[sheet], rows, header_row)
            remap = _reindex_column_map(kept)
            # data row i corresponds to original sheet row header_row + 1 + i
            hyperlinks = {
                (orig_row - header_row - 1, remap[col]): url
                for (orig_row, col), url in links.items()
                if orig_row - header_row - 1 >= 0 and col in remap
            }
            parts.append(
                SheetPart(
                    sheet=sheet,
                    label=f"{path.name}#{sheet}",
                    header_row=header_row,
                    header=header,
                    rows=data,
                    notes=notes,
                    hyperlinks=hyperlinks,
                )
            )
    finally:
        wb_normal.close()
    return parts


def _collect_hyperlinks(ws, rows: list[list[str]], header_row: int) -> dict[tuple[int, int], str]:
    """Hyperlink targets keyed by (original 1-based row, 0-based column).

    Only columns that show a hyperlink within the first 20 rows of the sheet
    are collected (s9.2).
    """
    width = max((len(r) for r in rows), default=0)
    link_columns: set[int] = set()
    for row_index in range(min(20, len(rows))):
        for col in range(width):
            cell = ws.cell(row=row_index + 1, column=col + 1)
            if cell.hyperlink is not None and cell.hyperlink.target:
                link_columns.add(col)
    if not link_columns:
        return {}
    links: dict[tuple[int, int], str] = {}
    for row_index in range(len(rows)):
        for col in link_columns:
            if col >= len(rows[row_index]):
                continue
            cell = ws.cell(row=row_index + 1, column=col + 1)
            if cell.hyperlink is not None and cell.hyperlink.target:
                links[(row_index + 1, col)] = cell.hyperlink.target
    return links


def read_file(
    path: Path, *, max_bytes: int = MAX_FILE_BYTES, max_rows: int = MAX_ROWS
) -> list[SheetPart]:
    """Read any supported file into SheetParts (s9.2)."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".xls":
        raise ValueError(
            f"{path.name}: Save the file as .xlsx and try again (the .xls "
            "format is not readable with the installed libraries)"
        )
    if suffix in _DELIMITED_SUFFIXES:
        return read_delimited(path, max_bytes=max_bytes, max_rows=max_rows)
    if suffix in _EXCEL_SUFFIXES:
        return read_excel(path, max_bytes=max_bytes, max_rows=max_rows)
    raise ValueError(f"Unsupported import format: {suffix}")
