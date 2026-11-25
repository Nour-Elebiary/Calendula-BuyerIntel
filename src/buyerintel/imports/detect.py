"""Column role detection for Door C (04_M9 s9.3, task M9.2.2).

Evidence-based role assignment: header aliases (config/intake.yaml,
s13.5) + value evidence from sampled cells + one position bonus, combined
and assigned greedily. A signature-keyed memo (`column_mapping_memo`) wins
when it still validates, and a single masked LLM call breaks ties or finds
a missing `name` column. Values are masked before any LLM sees them
(cut at 24 chars, digits -> 9, email local part -> x).
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from rapidfuzz import fuzz

from buyerintel.intake.config import IntakeConfig

ROLES = frozenset(
    {
        "name",
        "legal_name",
        "website",
        "email",
        "phone",
        "country",
        "city",
        "address",
        "person_name",
        "person_title",
        "booth",
        "products",
        "category",
        "linkedin",
        "social",
        "profile_url",
        "description",
        "registry_id",
        "vat_id",
    }
)
IGNORE = "ignore"
MULTI_ROLES = frozenset({"email", "phone", "social"})  # several columns allowed

ACCEPT_SCORE = 0.60  # s9.3.5: accept only scores at or above 0.60
MEMO_MIN_EVIDENCE = 0.5  # s9.3.7: memo role evidence must still reach 0.5
TIE_GAP = 0.10  # s9.3.6: two roles within 0.10 are ambiguous

SOCIAL_HOSTS = (
    "facebook.com",
    "instagram.com",
    "x.com",
    "twitter.com",
    "youtube.com",
    "tiktok.com",
    "pinterest.com",
    "vk.com",
    "t.me",
    "wa.me",
    "linkedin.com",
)

_BOOTH_RE = re.compile(r"^[A-Za-z]{0,3}\s?[-/]?\s?\d{1,4}[A-Za-z]?$")
_BOOTH_WORDS = ("hall", "stand", "booth", "halle")
_PHONE_DIGITS = re.compile(r"\d")
_URL_RE = re.compile(r"^(https?://|www\.)", re.IGNORECASE)
_HOSTISH_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9-]+)+$", re.IGNORECASE)


@dataclass
class MappingProposal:
    """The s9.3 detection result for one SheetPart."""

    label: str
    signature: str
    columns: dict[str, dict] = field(default_factory=dict)
    unmapped: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    confidence: float = 0.0

    def to_storage(self) -> dict:
        """The s9.3.9 shape for `import_batch.mapping`."""
        return {**self.columns, "unmapped": list(self.unmapped), "warnings": list(self.warnings)}


# ------------------------------------------------------------- normalization


def _normalize_header(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text)
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))
    folded = folded.lower()
    folded = re.sub(r"[^a-z0-9]+", " ", folded)
    return re.sub(r"\s+", " ", folded).strip()


def memo_signature(headers: list[str]) -> str:
    """sha256 of the sorted normalized headers (s9.3.7)."""
    joined = "|".join(sorted(_normalize_header(h) for h in headers))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def _host(value: str) -> str | None:
    text = value.strip()
    if not text or " " in text.strip():
        if not _URL_RE.match(text):
            return None
    try:
        candidate = text if "://" in text else f"https://{text}"
        host = urlsplit(candidate).hostname
    except ValueError:
        return None
    return (host or "").lower().removeprefix("www.") or None


def _is_url(value: str) -> bool:
    return bool(_URL_RE.match(value.strip()))


# ------------------------------------------------------------ value evidence


def _sample_indices(rows: list[list[str]], limit: int = 200) -> list[int]:
    """Non-empty-cell row indices: the first 100 and 100 evenly spaced."""
    non_empty = [i for i in range(len(rows)) if any(c and c.strip() for c in rows[i])]
    if len(non_empty) <= limit:
        return non_empty
    head, tail = non_empty[:100], non_empty[100:]
    step = max(1, len(tail) // 100)
    return head + tail[::step][:100]


def col_cell(row: list[str], index: int) -> str:
    return row[index] if index < len(row) else ""


def _column_values(rows: list[list[str]], col: int, indices: list[int]) -> list[str]:
    values = []
    for i in indices:
        cell = col_cell(rows[i], col)
        if cell and cell.strip():
            values.append(cell.strip())
    return values


def _share(values: list[str], predicate) -> float:
    if not values:
        return 0.0
    return sum(1 for v in values if predicate(v)) / len(values)


def _is_number(value: str) -> bool:
    try:
        float(value.replace(" ", "").replace(",", "."))
    except ValueError:
        return False
    return any(ch.isdigit() for ch in value)


def _is_email(value: str) -> bool:
    from buyerintel.intake.normalize import normalize_email

    return normalize_email(value) is not None


def _is_text(value: str) -> bool:
    return not _is_number(value) and not _is_email(value) and not _is_url(value)


def _looks_phone(value: str) -> bool:
    if len(_PHONE_DIGITS.findall(value)) < 7:
        return False
    from buyerintel.intake.normalize import normalize_phone

    return normalize_phone(value, None) is not None


def _country_column_index(headers: list[str], aliases: dict[str, list[str]]) -> int | None:
    """The country column by exact normalized alias match (row-wise hint)."""
    normalized = [_normalize_header(h) for h in headers]
    exact = {a for a in aliases.get("country", [])}
    for i, header in enumerate(normalized):
        if header in {_normalize_header(a) for a in exact}:
            return i
    return None


def _value_evidence(
    values: list[str], hints: list[str] | None, non_empty_share: float, config: IntakeConfig
) -> dict[str, float]:
    """Value evidence per role for one column's sampled values (s9.3.2)."""
    from buyerintel.intake.normalize import normalize_phone
    from buyerintel.resolve.countries import normalize_country

    evidence: dict[str, float] = {}
    if not values:
        return evidence

    hosts = [h for v in values if (h := _host(v))]
    url_values = [v for v in values if _is_url(v)]

    if _share(values, _is_email) >= 0.60:
        evidence["email"] = 0.95

    if hosts and _share(values, lambda v: _is_url(v) or bool(_HOSTISH_RE.match(v))) >= 0.60:
        companyish = sum(
            1
            for h in hosts
            if h in {n.lower() for n in config.non_company_hosts}
            or h.endswith(tuple(f".{n.lower()}" for n in config.non_company_hosts))
        )
        if companyish <= len(hosts) / 2:
            evidence["website"] = 0.90
        linkedin = sum(1 for h in hosts if h == "linkedin.com" or h.endswith(".linkedin.com"))
        social = sum(
            1
            for h in hosts
            if any(h == s or h.endswith(f".{s}") for s in SOCIAL_HOSTS if s != "linkedin.com")
        )
        if linkedin >= 0.60 * len(hosts):
            evidence["linkedin"] = 0.95
        elif social >= 0.60 * len(hosts):
            evidence["social"] = 0.90
        else:
            host_counts: dict[str, int] = {}
            for h in hosts:
                host_counts[h] = host_counts.get(h, 0) + 1
            if url_values and _share(values, _is_url) >= 0.60:
                top_host, top_count = max(host_counts.items(), key=lambda kv: kv[1])
                if top_count >= 0.80 * len(url_values):
                    evidence["profile_url"] = 0.85

    if (
        _share(
            values,
            lambda v: normalize_phone(v, None) is not None and len(_PHONE_DIGITS.findall(v)) >= 7,
        )
        >= 0.60
    ):
        evidence["phone"] = 0.90
    elif hints is not None and len(hints) == len(values) and any(hints):
        hinted = [normalize_phone(v, h) for v, h in zip(values, hints, strict=False)]
        if sum(1 for p in hinted if p) >= 0.60 * len(values) and all(
            len(_PHONE_DIGITS.findall(v)) >= 7 for v in values if normalize_phone(v, None) is None
        ):
            evidence["phone"] = 0.90

    if _share(values, lambda v: normalize_country(v) is not None) >= 0.60:
        evidence["country"] = 0.90

    if (
        _share(
            values,
            lambda v: bool(_BOOTH_RE.match(v)) or any(w in v.casefold() for w in _BOOTH_WORDS),
        )
        >= 0.60
    ):
        evidence["booth"] = 0.70

    if _share(values, _is_title_like) >= 0.40:
        evidence["person_title"] = 0.70

    lengths = [len(v) for v in values]
    if (
        _share(values, _is_text) >= 0.90
        and non_empty_share >= 0.90
        and len(set(values)) >= 0.90 * len(values)
        and lengths
        and 3 <= sum(lengths) / len(lengths) <= 60
    ):
        evidence["name"] = 0.60
    return evidence


_TITLE_WORDS: tuple[str, ...] | None = None


def _is_title_like(value: str) -> bool:
    """Match the title lexicon used by enrich/people (>= 40 percent rule)."""
    global _TITLE_WORDS
    if _TITLE_WORDS is None:
        from buyerintel.enrich.people.seniority import BUYING_ROLE_WORDS, SENIORITY_KEYWORDS

        words = {w.casefold() for words in SENIORITY_KEYWORDS.values() for w in words}
        words |= {w.casefold() for w in BUYING_ROLE_WORDS}
        _TITLE_WORDS = tuple(words)
    folded = value.casefold()
    return any(w in folded for w in _TITLE_WORDS)


# ------------------------------------------------------------ header evidence


def _header_score(header: str, aliases: list[str]) -> float:
    normalized = _normalize_header(header)
    if not normalized:
        return 0.0
    alias_set = {_normalize_header(a) for a in aliases}
    if normalized in alias_set:
        return 1.0
    tokens = set(normalized.split())
    for alias in alias_set:
        if set(alias.split()) and set(alias.split()) <= tokens:
            return 0.85
    if any(fuzz.token_set_ratio(normalized, alias) >= 88 for alias in alias_set):
        return 0.70
    return 0.0


# ----------------------------------------------------------------- detection


def detect_columns(
    part, *, config: IntakeConfig, llm=None, memo_mapping: dict | None = None
) -> MappingProposal:
    """Detect column roles for one SheetPart (s9.3)."""
    proposal = MappingProposal(label=part.label, signature=memo_signature(part.header))
    aliases = config.column_aliases
    hints_idx = _country_column_index(part.header, aliases)
    indices = _sample_indices(part.rows)

    col_evidence: dict[int, dict[str, float]] = {}
    non_empty_share: dict[int, float] = {}
    for col in range(len(part.header)):
        cells = [col_cell(part.rows[i], col) for i in range(len(part.rows))]
        non_empty_share[col] = _share(cells, lambda c: bool(c and c.strip()))
        values = _column_values(part.rows, col, indices)
        hints = None
        if hints_idx is not None and hints_idx != col:
            hints = [col_cell(part.rows[i], hints_idx) or "" for i in indices]
            hints = [h for h, v in zip(hints, values, strict=False)]
        col_evidence[col] = _value_evidence(values, hints, non_empty_share[col], config)

    # first text column with uniqueness above 0.9 gets the name position bonus
    position_col = None
    for col in range(len(part.header)):
        values = _column_values(part.rows, col, indices)
        if values and _share(values, _is_text) >= 0.90 and len(set(values)) > 0.90 * len(values):
            position_col = col
            break

    pairs = _score_pairs(part, aliases, col_evidence, position_col)
    accepted = _assign(pairs)

    _apply_memo(part, config, memo_mapping, col_evidence, non_empty_share, accepted, proposal)
    if memo_mapping is None or any(col not in accepted for col in range(len(part.header))):
        _llm_fallback(part, config, llm, col_evidence, accepted, proposal)

    _finalize(part, accepted, proposal)
    return proposal


def _score_pairs(part, aliases, col_evidence, position_col):
    """All (column, role) pairs with their combined scores (s9.3.4)."""
    pairs: list[tuple[float, int, str]] = []
    for col, evidence in col_evidence.items():
        for role in sorted(ROLES):
            h = _header_score(part.header[col], aliases.get(role, []))
            v = evidence.get(role, 0.0)
            if h == 0.0 and v == 0.0:
                continue
            score = min(1.0, max(h, v) + 0.10 * min(h, v))
            if role == "name" and col == position_col:
                score = min(1.0, score + 0.15)
            pairs.append((score, col, role))
    pairs.sort(key=lambda p: (-p[0], p[1], p[2]))
    return pairs


def _assign(pairs):
    """Greedy assignment (s9.3.5): one role per column, non-multi roles once."""
    accepted: dict[int, tuple[str, float]] = {}
    taken_roles: set[str] = set()
    for score, col, role in pairs:
        if score < ACCEPT_SCORE or col in accepted:
            continue
        if role in taken_roles and role not in MULTI_ROLES:
            continue
        accepted[col] = (role, score)
        taken_roles.add(role)
    return accepted


def _role_evidence(part, config, col, role, col_evidence, non_empty_share):
    """Recompute the combined score for (column, role) without position bonus."""
    aliases = config.column_aliases
    h = _header_score(part.header[col], aliases.get(role, []))
    v = col_evidence.get(col, {}).get(role, 0.0)
    if h == 0.0 and v == 0.0:
        return 0.0
    return min(1.0, max(h, v) + 0.10 * min(h, v))


def _memo_share(role: str, values: list[str], config: IntakeConfig) -> float:
    """Raw evidence share for a role, for memo validation (s9.3.7).

    Only roles with a value-evidence rule in s9.3.2 are validated; the rest
    have no rule, so their share is 1.0 (nothing to contradict).
    """
    if not values:
        return 1.0
    if role == "email":
        return _share(values, _is_email)
    if role == "website":
        return _share(values, lambda v: _is_url(v) or bool(_HOSTISH_RE.match(v)))
    if role in {"linkedin", "social", "profile_url"}:
        return _share(values, lambda v: _is_url(v) or bool(_HOSTISH_RE.match(v)))
    if role == "phone":
        return _share(values, _looks_phone)
    if role == "country":
        from buyerintel.resolve.countries import normalize_country

        return _share(values, lambda v: normalize_country(v) is not None)
    if role == "booth":
        return _share(
            values,
            lambda v: bool(_BOOTH_RE.match(v)) or any(w in v.casefold() for w in _BOOTH_WORDS),
        )
    if role == "name":
        return _share(values, _is_text)
    return 1.0


def _apply_memo(part, config, memo_mapping, col_evidence, non_empty_share, accepted, proposal):
    """s9.3.7: a stored mapping wins when it still validates."""
    if memo_mapping is None:
        return
    headers = {h: i for i, h in enumerate(part.header)}
    problems = []
    for header, role in memo_mapping.items():
        col = headers.get(header)
        if col is None or (role != IGNORE and role not in ROLES):
            problems.append(header)
            continue
        if role == IGNORE:
            continue
        values = _column_values(part.rows, col, _sample_indices(part.rows))
        if _memo_share(role, values, config) < MEMO_MIN_EVIDENCE:
            problems.append(header)
    if problems:
        proposal.warnings.append(f"memo rejected for {', '.join(problems)}; using detection")
        return
    for header, role in memo_mapping.items():
        col = headers[header]
        if role == IGNORE:
            accepted[col] = (IGNORE, 1.0)
            proposal.columns[header] = {"role": IGNORE, "score": 1.0, "method": "memo"}
            continue
        score = _role_evidence(part, config, col, role, col_evidence, non_empty_share)
        accepted[col] = (role, score)
        proposal.columns[header] = {"role": role, "score": score, "method": "memo"}


def _mask(value: str) -> str:
    """Cut at 24 chars, digits -> 9, email local part -> x (s9.3.6)."""
    text = value[:24]
    local, sep, rest = text.partition("@")
    if sep:
        text = "x" + sep + rest
    return re.sub(r"\d", "9", text)


def _contradicts(role: str, values: list[str]) -> bool:
    """The value evidence must not contradict an accepted LLM role."""
    if not values:
        return True
    if role == "email":
        return not any("@" in v for v in values)
    if role == "phone":
        return not any(len(_PHONE_DIGITS.findall(v)) >= 7 for v in values)
    if role == "country":
        from buyerintel.resolve.countries import normalize_country

        return not any(normalize_country(v) for v in values)
    if role in {"website", "linkedin", "social", "profile_url"}:
        return not any(_is_url(v) or _HOSTISH_RE.match(v) for v in values)
    if role == "name":
        return not any(_is_text(v) for v in values)
    return False


def _llm_fallback(part, config, llm, col_evidence, accepted, proposal):
    """s9.3.6: ONE masked call when no name column or a tie is unresolved.

    When no `name` role was accepted the whole table failed detection, so
    every column with at least 3 non-empty values is sent (the LLM may
    override an evidence pick whose value evidence does not contradict its
    role); otherwise only the tied unassigned columns are sent.
    """

    def _has_values(col: int) -> bool:
        return len(_column_values(part.rows, col, _sample_indices(part.rows))) >= 3

    no_name = not any(role == "name" for role, _ in accepted.values())
    if no_name:
        ambiguous = [col for col in range(len(part.header)) if _has_values(col)]
    else:
        ambiguous = []
        for col in range(len(part.header)):
            if col in accepted or not _has_values(col):
                continue
            scores = sorted(col_evidence.get(col, {}).values(), reverse=True)
            if len(scores) >= 2 and scores[0] - scores[1] <= TIE_GAP:
                ambiguous.append(col)
    if not ambiguous or llm is None:
        return
    payload = {}
    for col in ambiguous:
        values = [_mask(v) for v in _column_values(part.rows, col, _sample_indices(part.rows))[:5]]
        payload[part.header[col]] = values
    prompt = (
        "Assign one column role to each header of a spreadsheet. "
        f"Valid roles: {', '.join(sorted(ROLES))} or 'ignore'. "
        "The values are masked: digits were replaced with 9 and email local "
        "parts with x. Choose the role the values fit best.\n"
        + "\n".join(f"{header}: {values}" for header, values in payload.items())
    )
    schema = {"columns": {header: "role or ignore" for header in payload}}
    try:
        answer = llm.complete_json(
            prompt, schema=schema, task="bulk_extraction", data_class="public"
        )
    except Exception as exc:  # noqa: BLE001 - fallback only
        proposal.warnings.append(f"llm fallback failed: {exc}")
        return
    roles = answer.get("columns") if isinstance(answer, dict) else None
    if not isinstance(roles, dict):
        proposal.warnings.append("llm fallback returned no columns")
        return
    sent = {part.header[col]: col for col in ambiguous}
    for header, role in roles.items():
        col = sent.get(header)
        if col is None:
            continue
        if role not in ROLES and role != IGNORE:
            continue
        values = _column_values(part.rows, col, _sample_indices(part.rows))
        if role != IGNORE and _contradicts(role, values):
            continue
        score = _role_evidence(part, config, col, role, col_evidence, {}) if role != IGNORE else 1.0
        accepted[col] = (role, score)
        proposal.columns[header] = {"role": role, "score": score, "method": "llm"}


def _finalize(part, accepted, proposal):
    """s9.3.8/9.3.9: unmapped columns, confidence and the columns dict."""
    core = ("name", "website", "country", "email")
    scores = []
    for col, (role, score) in sorted(accepted.items()):
        header = part.header[col]
        if header not in proposal.columns:
            proposal.columns[header] = {"role": role, "score": score, "method": "evidence"}
        if role in core:
            scores.append(score)
            if role == "name" and score < ACCEPT_SCORE:
                scores = [0.0]  # s9.3.8: name under 0.6 -> 0
                break
    proposal.confidence = sum(scores) / len(scores) if scores else 0.0
    proposal.unmapped = [part.header[col] for col in range(len(part.header)) if col not in accepted]


def load_memo(session, signature: str):
    """The `column_mapping_memo` row for a signature, or None (s9.3.7).

    A plain read: `times_used` counts saves, not lookups.
    """
    from sqlalchemy import select

    from buyerintel.db.models import ColumnMappingMemo

    return session.execute(
        select(ColumnMappingMemo).where(ColumnMappingMemo.signature == signature)
    ).scalar_one_or_none()


def save_memo(session, signature: str, mapping: dict) -> None:
    """Upsert a (user-edited or detected) mapping under its signature."""
    from sqlalchemy import select

    from buyerintel.db.models import ColumnMappingMemo
    from buyerintel.timeutil import utcnow

    row = session.execute(
        select(ColumnMappingMemo).where(ColumnMappingMemo.signature == signature)
    ).scalar_one_or_none()
    if row is None:
        row = ColumnMappingMemo(signature=signature)
        session.add(row)
        row.times_used = 0
    row.mapping = dict(mapping)
    row.times_used = (row.times_used or 0) + 1
    row.last_used_at = utcnow()
