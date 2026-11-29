"""Row conversion for Door C (04_M9 s9.4, task M9.2.3).

Converts one SheetPart + its MappingProposal into IntakeRow objects:
mixed contact cells are split and classified by value, multi-value
website cells keep the first URL, a country in brackets moves out of the
name, single-cell rows become group labels (copied to the rows below via
extra['group']), junk/total/short/repeated-header rows are skipped with a
reason, and name-cell hyperlinks become profile_url (one shared host =
source site) or website.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from buyerintel.imports.detect import _HOSTISH_RE, _is_url
from buyerintel.imports.reader import SheetPart
from buyerintel.intake.core import IntakeRow

_BRACKET_RE = re.compile(r"\s*\(([^()]+)\)\s*$")
_SPLIT_RE = re.compile(r"[;,\n\r]+")  # safe separators; / is only used
# on chunks that do not classify as a whole (a URL survives)
_JUNK_NAMES = {"total", "count", "page"}

# roles whose IntakeRow field is a plain string, keyed by role
_TEXT_FIELDS = {
    "legal_name": "legal_name",
    "city": "city",
    "address": "address",
    "person_name": "person_name",
    "person_title": "person_title",
    "booth": "booth",
    "category": "category",
    "products": "products_text",
    "country": "country",
}
# roles with no IntakeRow field of their own: stored in extra under the
# role name (intake's registries read extra['registry_id']/['vat_id'])
_EXTRA_ROLES = {"description", "registry_id", "vat_id"}


@dataclass
class RowResult:
    """The s9.4 conversion outcome for one SheetPart."""

    rows: list[IntakeRow] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)  # {row, reason}


def _mapping_columns(mapping) -> tuple[dict[str, dict], list[str]]:
    """Accept a MappingProposal or a stored mapping dict (flat or nested)."""
    if hasattr(mapping, "columns"):
        return dict(mapping.columns), list(mapping.unmapped)
    if isinstance(mapping.get("columns"), dict):
        return dict(mapping["columns"]), list(mapping.get("unmapped") or [])
    columns = {
        k: v
        for k, v in mapping.items()
        if k not in ("unmapped", "warnings") and isinstance(v, dict)
    }
    unmapped = list(mapping.get("unmapped") or [])
    return columns, unmapped


def _pieces(cell: str) -> list[str]:
    """s9.4.1: split a cell on ; , / newlines and whitespace - but a chunk
    that classifies as a whole (URL, email, phone) is never split, so
    'https://a.example/p/1' and '+49 30 121314' survive."""
    out: list[str] = []
    for chunk in _SPLIT_RE.split(cell):
        chunk = chunk.strip()
        if not chunk:
            continue
        if _classify(chunk) is not None:
            out.append(chunk)
            continue
        out.extend(p for p in (w.strip() for w in re.split(r"[/\s]+", chunk)) if p)
    return out


def _classify(value: str) -> str | None:
    """'email' | 'phone' | 'url' | 'host' | None - by value (s9.4.1)."""
    from buyerintel.intake.normalize import normalize_email, normalize_phone

    if "@" in value and normalize_email(value):
        return "email"
    if normalize_phone(value, None):
        return "phone"
    if _is_url(value) or _HOSTISH_RE.match(value):
        return "url"
    return None


def _route_piece(value: str, kind: str, row: IntakeRow) -> None:
    if kind == "email":
        row.emails.append(value)
    elif kind == "phone":
        row.phones.append(value)
    elif kind == "url":
        if row.website is None:
            row.website = value
        else:
            row.social_urls.append(value)


def _fill_cell(row: IntakeRow, role: str, cell: str, header: str) -> None:
    """Fill one IntakeRow from one mapped cell (s9.4.1/9.4.2)."""
    if role == "name":
        row.name = cell
        return
    if role == "website":
        for piece in _pieces(cell):
            kind = _classify(piece)
            if kind in {"url", "host"}:
                if row.website is None:
                    row.website = piece
                else:
                    row.social_urls.append(piece)
        return
    if role == "email":
        row.emails.extend(p for p in _pieces(cell) if _classify(p) == "email")
        return
    if role == "phone":
        for piece in _pieces(cell):
            kind = _classify(piece)
            if kind == "phone":
                row.phones.append(piece)
            elif kind == "email":
                row.emails.append(piece)
            elif kind == "url":
                _route_piece(piece, "url", row)
        return
    if role in {"linkedin", "social", "profile_url"}:
        for piece in _pieces(cell):
            if _is_url(piece) or _HOSTISH_RE.match(piece):
                if role == "linkedin":
                    row.linkedin_url = row.linkedin_url or piece
                elif role == "profile_url":
                    row.profile_url = row.profile_url or piece
                else:
                    row.social_urls.append(piece)
        return
    if role == "person_name":
        # a mixed Contact cell: contact values are routed, text stays
        texts = []
        for piece in _pieces(cell):
            kind = _classify(piece)
            if kind is None:
                texts.append(piece)
            else:
                _route_piece(piece, kind, row)
        if texts and row.person_name is None:
            row.person_name = " ".join(texts)
        return
    if role in _TEXT_FIELDS:
        setattr(row, _TEXT_FIELDS[role], cell)
        return
    if role in _EXTRA_ROLES:
        row.extra[role] = cell


def _apply_bracket_country(row: IntakeRow) -> None:
    """s9.4.3: 'Acme Ltd (UK)' -> name 'Acme Ltd', country 'United Kingdom'."""
    from buyerintel.resolve.countries import normalize_country

    if not row.name:
        return
    match = _BRACKET_RE.search(row.name)
    if not match:
        return
    country = normalize_country(match.group(1))
    if country is None or row.country:
        return
    row.country = country
    row.name = _BRACKET_RE.sub("", row.name, count=1).strip()


def _cell(part: SheetPart, row_index: int, col: int) -> str:
    row = part.rows[row_index]
    return row[col] if col < len(row) else ""


def _hyperlink_role(part: SheetPart, name_col: int | None, profile_mapped: bool) -> str | None:
    """s9.4.6: name-cell hyperlinks -> 'profile_url' (one shared host) or
    'website' (mixed hosts); None when they must not be used."""
    if profile_mapped or name_col is None:
        return None
    targets = [url for (row, col), url in part.hyperlinks.items() if col == name_col and url]
    if not targets:
        return None
    hosts = []
    for url in targets:
        try:
            host = url.split("://", 1)[-1].split("/", 1)[0].lower()
        except (IndexError, ValueError):
            host = ""
        hosts.append(host.removeprefix("www."))
    top = max(set(hosts), key=hosts.count)
    return "profile_url" if hosts.count(top) >= 0.8 * len(hosts) else "website"


def rows_from_part(part: SheetPart, mapping) -> RowResult:
    """Convert one SheetPart to IntakeRows (s9.4)."""
    columns, unmapped = _mapping_columns(mapping)
    role_by_col = {}
    name_col = None
    for header, entry in columns.items():
        if header not in part.header:
            continue
        col = part.header.index(header)
        role = entry.get("role")
        if role == "ignore":
            continue
        role_by_col[col] = role
        if role == "name":
            name_col = col
    if name_col is None and 0 not in role_by_col:
        pass  # name-less parts error per row
    other_mapped = any(role != "name" for role in role_by_col.values())
    link_role = _hyperlink_role(part, name_col, "profile_url" in role_by_col.values())

    result = RowResult()
    current_group: str | None = None
    for row_index in range(len(part.rows)):
        sheet_row = (part.header_row or 1) + 1 + row_index
        cells = {col: _cell(part, row_index, col) for col in role_by_col}
        non_empty = [c for c in cells.values() if c.strip()]
        name_cell = _cell(part, row_index, name_col) if name_col is not None else ""

        # repeated header rows (s9.4.5)
        folded = [c.strip().casefold() for c in non_empty]
        if folded and folded == [h.strip().casefold() for h in part.header if h.strip()]:
            result.errors.append({"row": sheet_row, "reason": "repeated header"})
            continue
        # junk and short names (s9.4.5) - before the group-label rule so a
        # stray 'total' row is reported, not swallowed as a label
        junk = name_cell.strip().casefold()
        if name_col is None:
            result.errors.append({"row": sheet_row, "reason": "no name column detected"})
            continue
        if not name_cell.strip():
            result.errors.append({"row": sheet_row, "reason": "missing name"})
            continue
        if junk in _JUNK_NAMES:
            result.errors.append({"row": sheet_row, "reason": "junk name"})
            continue
        if len(name_cell.strip()) < 2:
            result.errors.append({"row": sheet_row, "reason": "name too short"})
            continue
        # group rows (s9.4.4): one non-empty cell in the first or name
        # column, in a part with at least one other mapped column
        if other_mapped and len(non_empty) == 1:
            label_cell = _cell(part, row_index, name_col)
            if not label_cell.strip():
                for col in role_by_col:
                    if _cell(part, row_index, col).strip():
                        label_cell = _cell(part, row_index, col)
                        break
            current_group = label_cell.strip()
            continue

        row = IntakeRow(name="")
        if current_group:
            row.extra["group"] = current_group
        for col, role in sorted(role_by_col.items()):
            cell = cells[col]
            if cell.strip():
                _fill_cell(row, role, cell, part.header[col])
        # unmapped columns are preserved in extra, verbatim (s9.3.5)
        for header in unmapped:
            if header in part.header:
                col = part.header.index(header)
                cell = _cell(part, row_index, col)
                if cell.strip():
                    row.extra[header] = cell
        # name-cell hyperlinks (s9.4.6)
        if link_role and (row_index, name_col) in part.hyperlinks:
            target = part.hyperlinks[(row_index, name_col)]
            if link_role == "profile_url":
                row.profile_url = row.profile_url or target
            elif row.website is None:
                row.website = target
        _apply_bracket_country(row)
        result.rows.append(row)
    return result


def predict_richness(rows) -> dict[str, int]:
    """Preview estimate of the s5.4 richness classes for converted rows
    (the Import page shows it before the intake runs).

    Mirrors `intake.classify.classify_richness` precedence per IntakeRow:
    rich (website + country + contact) > site_only (website) >
    profile_link > located (location or contact) > name_only. `url_only`
    is not distinguishable from an IntakeRow (the website field covers
    both domain and unclassified URL), so rows that would resolve to it
    after normalization are estimated as site_only; the exact classes
    come from the batch result card after the import runs.
    """
    out: dict[str, int] = {}
    for row in rows:
        has_domain = bool(row.website)
        has_contact = bool(row.emails or row.phones)
        has_location = bool(row.country or row.city or row.address)
        if has_domain and row.country and has_contact:
            cls = "rich"
        elif has_domain:
            cls = "site_only"
        elif row.profile_url:
            cls = "profile_link"
        elif has_location or has_contact:
            cls = "located"
        else:
            cls = "name_only"
        out[cls] = out.get(cls, 0) + 1
    return out
