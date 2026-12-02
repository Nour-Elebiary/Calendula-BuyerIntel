"""EXPO_REFRESH: the expo website re-check (04_M9 s7.6, task M9.3.7).

For one expo: fetch `expo.website` (FetchLadder), extract dates and
edition years (JSON-LD `Event` startDate/endDate first; otherwise date
patterns near the words 'dates'/'when'; or a year in the page title -
only dates between today minus 1 year and today plus 3 years are
accepted), venue and city (JSON-LD only - the spec defines no text
fallback), and the exhibitor-list URL (via find_list_pages). Updates the
expo, creates/updates the edition per year found, sets
upcoming/past, applies the next_check_at rules (within 120 days -> +7d,
later -> +30d, past -> +90d) and reports the changes (new edition year,
changed list URL) that make the caller enqueue MINE_SOURCE.
"""
from __future__ import annotations

import calendar
import json
import logging
import re
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from buyerintel.access.types import Deferred
from buyerintel.db.models import Expo, ExpoEdition
from buyerintel.enrich.fetch import BlockedError, FetchLadder
from buyerintel.sources.config import load_sources_config
from buyerintel.sources.scenarios import is_js_shell, visible_text
from buyerintel.timeutil import utcnow

log = logging.getLogger(__name__)

_MONTHS: dict[str, int] = {}
for _i in range(1, 13):
    _MONTHS[calendar.month_name[_i].lower()] = _i
    _MONTHS[calendar.month_abbr[_i].lower()] = _i
_MONTHS["sept"] = 9
# longest-first so 'september' wins over 'sep' in the alternation;
# CAPTURING group - the matched name is looked up in _MONTHS
_MONTH_GROUP = "(" + "|".join(
    sorted((_MONTHS), key=len, reverse=True)) + ")"

_ISO_RE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)")
_DOT_RE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b")
_SLASH_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
_RANGE_RE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s*(?:-|\u2013|\u2014|to|bis)\s*"
    r"(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MONTH_GROUP +
    r"\.?,?\s+(\d{4})\b", re.I)
_SINGLE_RE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MONTH_GROUP +
    r"\.?,?\s+(\d{4})\b", re.I)
_US_RANGE_RE = re.compile(
    r"\b" + _MONTH_GROUP + r"\.?\s+(\d{1,2})\s*(?:-|\u2013|\u2014|to)\s*"
    r"(\d{1,2})\s*,?\s+(\d{4})\b", re.I)
_US_SINGLE_RE = re.compile(
    r"\b" + _MONTH_GROUP + r"\.?\s+(\d{1,2})\s*,?\s+(\d{4})\b", re.I)
_DATE_HINT_RE = re.compile(r"\b(dates|when)\b", re.I)
_LDJSON_RE = re.compile(
    r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.I | re.S)
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_YEAR_RE = re.compile(r"\b(20\d{2})\b")

_HINT_WINDOW = 160  # chars after 'dates'/'when' scanned for a date

# (today minus 1 year, today plus 3 years) acceptance window (s7.6 item 2)
_MIN_YEARS_BACK = 1
_MAX_YEARS_AHEAD = 3


def _mk_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _month_no(name: str) -> int | None:
    return _MONTHS.get(name.strip(". ").lower())


def _parse_date(raw) -> date | None:
    """A date from JSON-LD (ISO, possibly with a time part) or text."""
    if raw is None:
        return None
    text = str(raw).strip()
    m = _ISO_RE.search(text)
    if m:
        return _mk_date(int(m[1]), int(m[2]), int(m[3]))
    m = _DOT_RE.search(text)
    if m:
        return _mk_date(int(m[3]), int(m[2]), int(m[1]))
    m = _SLASH_RE.search(text)
    if m:
        return _mk_date(int(m[3]), int(m[2]), int(m[1]))  # d/m/y
    return None


def _pair_from(match: re.Match, kind: str) -> tuple[date | None, date | None]:
    """(start, end) for one text match."""
    if kind == "range":                       # 15-19 October 2028
        month = _month_no(match[3])
        return (_mk_date(int(match[4]), month, int(match[1])),
                _mk_date(int(match[4]), month, int(match[2])))
    if kind == "us_range":                    # October 15-19, 2028
        month = _month_no(match[1])
        return (_mk_date(int(match[4]), month, int(match[2])),
                _mk_date(int(match[4]), month, int(match[3])))
    if kind == "single":                      # 15 October 2028
        month = _month_no(match[2])
        return _mk_date(int(match[3]), month, int(match[1])), None
    if kind == "us_single":                   # October 15, 2028
        month = _month_no(match[1])
        return _mk_date(int(match[3]), month, int(match[2])), None
    if kind == "ymd":                         # 2028-10-15
        return _mk_date(int(match[1]), int(match[2]), int(match[3])), None
    month = int(match[2])                     # d.m.y / d/m/y
    return _mk_date(int(match[3]), month, int(match[1])), None


_TEXT_PATTERNS: tuple[tuple[re.Pattern, str], ...] = (
    (_ISO_RE, "ymd"), (_DOT_RE, "dmy"), (_SLASH_RE, "dmy"),
    (_RANGE_RE, "range"), (_SINGLE_RE, "single"),
    (_US_RANGE_RE, "us_range"), (_US_SINGLE_RE, "us_single"),
)


def _dates_from_text(html: str) -> list[tuple[date, date | None]]:
    """Dates near the words 'dates'/'when' in the visible text (s7.6)."""
    text = " ".join(visible_text(html or "").split())
    # tag stripping can glue words together ("...2028Dates:") - separate
    # digit/letter joins so the hint and the date patterns see words
    text = re.sub(r"(?<=[0-9])(?=[A-Za-z])|(?<=[A-Za-z])(?=[0-9])", " ", text)
    out: list[tuple[date, date | None]] = []
    for hint in _DATE_HINT_RE.finditer(text):
        window = text[hint.end():hint.end() + _HINT_WINDOW]
        for rx, kind in _TEXT_PATTERNS:
            hit = rx.search(window)
            if hit is None:
                continue
            start, end = _pair_from(hit, kind)
            if start is not None:
                out.append((start, end))
            break
    return out


def _walk_events(data):
    """Every JSON-LD dict with @type Event, through @graph/subEvent lists."""
    if isinstance(data, list):
        for item in data:
            yield from _walk_events(item)
    elif isinstance(data, dict):
        types = data.get("@type")
        types = types if isinstance(types, list) else [types]
        if "Event" in [str(t) for t in types if t]:
            yield data
        for key in ("@graph", "subEvent", "itemListElement"):
            child = data.get(key)
            if child is not None:
                yield from _walk_events(child)


def _events_from_jsonld(html: str) -> list[dict]:
    out: list[dict] = []
    for block in _LDJSON_RE.findall(html or ""):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        out.extend(_walk_events(data))
    return out


def _event_candidate(ev: dict) -> tuple[date, date | None, str | None, str | None] | None:
    """(start, end, venue, city) from one JSON-LD Event."""
    start = _parse_date(ev.get("startDate"))
    if start is None:
        return None
    end = _parse_date(ev.get("endDate"))
    venue = city = None
    location = ev.get("location")
    if isinstance(location, dict):
        if location.get("name"):
            venue = str(location["name"])
        address = location.get("address")
        if isinstance(address, dict) and address.get("addressLocality"):
            city = str(address["addressLocality"])
    elif isinstance(location, str):
        venue = location
    return start, end, venue, city


def _title_years(html: str) -> list[int]:
    m = _TITLE_RE.search(html or "")
    if not m:
        return []
    return [int(y) for y in _YEAR_RE.findall(m.group(1))]


def _in_range(start: date, today: date) -> bool:
    """s7.6: only dates between today minus 1 year and today plus 3 years."""
    low = today.replace(year=today.year - _MIN_YEARS_BACK)
    high = today.replace(year=today.year + _MAX_YEARS_AHEAD)
    return low <= start <= high


def _fetch_website(session: Session, expo: Expo,
                   ladder_config: dict | None) -> tuple[str | None, list[str]]:
    """Fetch expo.website through the ladder; returns (html, notes)."""
    ladder = FetchLadder(session, config=ladder_config)
    try:
        page = ladder.fetch(expo.website)
    except Deferred:
        raise   # 'not now' - the job handler defers (10.1, M10.5.5)
    except BlockedError as exc:
        return None, [f"blocked: {exc}"]
    except Exception as exc:  # noqa: BLE001 - DNS/TLS/anything else
        return None, [f"{type(exc).__name__}: {exc}"]
    html = page.html or ""
    if is_js_shell(html):
        return None, ["JavaScript shell - the browser rung is needed for "
                      "dates; refresh skipped"]
    return html, []


def expo_refresh(
    session: Session, expo: Expo, *, ladder_config: dict | None = None,
    today: date | None = None,
) -> dict:
    """EXPO_REFRESH for one expo (s7.6 item 2-3): fetch the website,
    extract dates/years/venue/city/list URL, update the expo and its
    editions, apply the next_check_at rules, and report the changes that
    make the caller enqueue MINE_SOURCE. `today` is injectable for tests;
    it defaults to utcnow()."""
    cfg = load_sources_config()
    today = today or utcnow().date()
    changes: list[str] = []

    def _fail(notes: list[str]) -> dict:
        return {"ok": False, "notes": notes, "changes": [], "years": [],
                "trigger_year": None, "next_start": None, "next_end": None,
                "list_url": None, "next_check_days": None}

    if not (expo.website or "").strip():
        return _fail(["no website to check"])
    html, notes = _fetch_website(session, expo, ladder_config)
    if html is None:
        return _fail(notes)

    {e.year for e in session.scalars(
        select(ExpoEdition).where(ExpoEdition.expo_id == expo.id)).all()}
    old_list_url = expo.exhibitor_list_url

    # candidates: (start, end, year, venue, city); JSON-LD first (s7.6)
    candidates: list[tuple[date, date | None, int, str | None, str | None]] = []
    for ev in _events_from_jsonld(html):
        cand = _event_candidate(ev)
        if cand is not None and _in_range(cand[0], today):
            start, end, venue, city = cand
            candidates.append((start, end, start.year, venue, city))
    for start, end in _dates_from_text(html):
        if _in_range(start, today):
            candidates.append((start, end, start.year, None, None))
    for year in _title_years(html):           # a year in the page title
        if today.year - _MIN_YEARS_BACK <= year <= today.year + _MAX_YEARS_AHEAD:
            candidates.append((None, None, year, None, None))

    # one candidate per year - the first wins (JSON-LD preferred)
    by_year: dict[int, tuple] = {}
    for cand in candidates:
        by_year.setdefault(cand[2], cand)
    years = sorted(by_year)

    if not years:
        notes.append("no dates or years found on the website")
        return _fail(notes)

    dated = [c for c in candidates if c[0] is not None]
    upcoming = [c for c in dated if c[0] >= today]
    chosen = min(upcoming, key=lambda c: c[0]) if upcoming else (
        max(dated, key=lambda c: c[0]) if dated else None)

    expo.last_checked_at = utcnow()
    next_start = chosen[0] if chosen else None
    next_end = chosen[1] if chosen else None
    if next_start is not None:
        expo.next_start = next_start
        expo.next_end = next_end
        expo.status = "upcoming" if next_start >= today else "past"
        if chosen[3]:
            expo.venue = chosen[3]
        if chosen[4]:
            expo.city = chosen[4]

    # exhibitor-list URL via find_list_pages (s7.6 item 2)
    from buyerintel.exhibitors.auto import find_list_pages

    best = find_list_pages(html, expo.website)
    list_url = best[0]["url"] if best else None
    if list_url:
        expo.exhibitor_list_url = list_url
        if old_list_url and list_url != old_list_url:
            notes.append(f"list URL changed: {old_list_url} -> {list_url}")
            changes.append("list URL changed")

    # one edition per year found; a NEW year is a change (s7.6 item 3)
    trigger_year: int | None = None
    for year in years:
        cand = by_year[year]
        edition = session.scalar(select(ExpoEdition).where(
            ExpoEdition.expo_id == expo.id, ExpoEdition.year == year))
        if edition is None:
            edition = ExpoEdition(expo_id=expo.id, year=year)
            session.add(edition)
            session.flush()
            changes.append(f"new edition year {year}")
            trigger_year = trigger_year or year
        if cand[0] is not None:
            edition.start_date = cand[0]
            edition.end_date = cand[1]
        if list_url:
            edition.exhibitor_list_url = list_url
    if trigger_year is None and chosen is not None:
        trigger_year = chosen[2]

    # next_check_at rules (s7.6 item 3; config expo_check_days). The expo
    # table has no next_check_at column (s4.3), so the window is computed
    # and reported - the scheduler (M9.4.5) consumes it.
    next_check_days = None
    if next_start is not None:
        delta = (next_start - today).days
        if delta < 0:
            next_check_days = cfg.expo_check_days.past       # 90
        elif delta <= cfg.expo_check_days.soon_window_days:  # 120
            next_check_days = cfg.expo_check_days.soon       # 7
        else:
            next_check_days = cfg.expo_check_days.later      # 30
    else:
        notes.append("dates found only as bare years - no check window")

    session.flush()
    return {"ok": True, "notes": notes, "changes": changes, "years": years,
            "trigger_year": trigger_year,
            "next_start": next_start.isoformat() if next_start else None,
            "next_end": next_end.isoformat() if next_end else None,
            "list_url": list_url, "next_check_days": next_check_days}
