"""Door A scenarios (04_M9 s7.4, task M9.3.1).

The scenario interface: `ScenarioResult`, the `Scenario` protocol and
`PageContext`. The L2/L4/L5/L8/L12 classes WRAP the existing
`exhibitors/auto.py` functions unchanged (`exhibitors_from_cards`,
`exhibitors_from_json`, `exhibitors_from_payload_json`, `param_variants`,
`detect_embeds`) - their behavior and tests stay as they are.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from buyerintel.intake.core import IntakeRow

if TYPE_CHECKING:
    pass

MAX_ROWS = 5000  # s7.4 ladder safety cap

_JS_SHELL_CHARS = 500  # s7.7: visible text under 500 chars
_SCRIPT_RE = re.compile(r"<script\b.*?</script>", re.I | re.S)
_TAG_RE = re.compile(r"<[^>]+>")


@dataclass
class RenderResult:
    """What a browser render returns (s7.8)."""

    html: str
    json_payloads: list[str] = field(default_factory=list)
    final_url: str | None = None


@dataclass
class ScenarioResult:
    """What one scenario run returns (s7.4)."""

    ok: bool
    rows: list[IntakeRow]
    pages: int = 1
    notes: list[str] = field(default_factory=list)
    error_class: str | None = None  # s7.7 classes
    http_status: int | None = None


@dataclass
class PageContext:
    """What a scenario sees (s7.4)."""

    url: str
    html: str
    fetch: Callable[[str], str] | None = None
    render: Callable[..., RenderResult] | None = None
    recipe: dict | None = None
    seen: set[str] = field(default_factory=set)  # normalized names
    _selector: Any = field(default=None, repr=False, compare=False)

    @property
    def selector(self):
        """A scrapling `Selector` built from the html, built lazily."""
        if self._selector is None:
            from scrapling.parser import Selector

            self._selector = Selector(self.html or "")
        return self._selector


@runtime_checkable
class Scenario(Protocol):
    """One list-page scenario (s7.4)."""

    id: str

    def applies(self, ctx: PageContext) -> float: ...

    def run(self, ctx: PageContext, *, max_pages: int) -> ScenarioResult: ...


def _visible_text(html: str) -> str:
    """Rough visible text: scripts and tags stripped (s7.7 shell check)."""
    return _TAG_RE.sub("", _SCRIPT_RE.sub("", html or ""))


def _to_intake_row(row: dict, source_url: str, ctx: PageContext) -> IntakeRow:
    """One extraction dict (name/website/country/city + extras) -> IntakeRow
    (s7.4 rules: the row's page is source_url, unmapped keys stay in extra)."""
    name = (row.get("name") or "").strip()
    extra = {k: v for k, v in row.items() if k not in ("name", "website", "country", "city") and v}
    return IntakeRow(
        name=name,
        website=row.get("website"),
        country=row.get("country"),
        city=row.get("city"),
        source_url=source_url,
        extra=extra,
    )


def _collect(
    rows_dicts: list[dict], ctx: PageContext, source_url: str | None = None
) -> list[IntakeRow]:
    """Convert extraction dicts to IntakeRows, de-duplicated on ctx.seen."""
    out: list[IntakeRow] = []
    for row in rows_dicts:
        name = (row.get("name") or "").strip().casefold()
        if not name or name in ctx.seen:
            continue
        ctx.seen.add(name)
        out.append(_to_intake_row(row, source_url or ctx.url, ctx))
    return out


class _AutoScenario:
    """Shared plumbing for the wrappers around exhibitors/auto.py."""

    id = ""

    def applies(self, ctx: PageContext) -> float:
        raise NotImplementedError

    def run(self, ctx: PageContext, *, max_pages: int) -> ScenarioResult:
        raise NotImplementedError


def _extract_all(html: str, url: str) -> list[dict]:
    """static -> cards -> json; the first pass with ANY rows wins.

    The same order extract_with_ladder uses; reuses the existing
    functions unchanged.
    """
    from buyerintel.exhibitors.auto import (
        exhibitors_from_cards,
        exhibitors_from_json,
        exhibitors_from_static,
    )

    for found in (
        exhibitors_from_static(html, url),
        exhibitors_from_cards(html, url),
        exhibitors_from_json(html),
    ):
        if found:
            return found
    return []


class L2(_AutoScenario):
    """Static cards (s7.4): existing `exhibitors_from_cards`."""

    id = "L2"
    _CARD_TOKEN_RE = re.compile(
        r"exhibitor|card|item|entry|participant|"
        r"company|brand"
    )

    def applies(self, ctx: PageContext) -> float:
        try:
            cards = [
                el
                for el in ctx.selector.css("[class]")
                if self._CARD_TOKEN_RE.search(el.attrib.get("class") or "")
            ]
            for card in cards[:3]:
                similar = card.find_similar()
                if len(similar) >= 8:
                    full = [card, *list(similar)]
                    if all(e.css("a") or e.css("h1,h2,h3,h4,h5,h6") for e in full):
                        return 1.0
        except Exception:  # noqa: BLE001 - detection never raises
            return 0.0
        return 0.0

    def run(self, ctx: PageContext, *, max_pages: int) -> ScenarioResult:
        from buyerintel.exhibitors.auto import exhibitors_from_cards

        found = exhibitors_from_cards(ctx.html, ctx.url)
        rows = _collect(found, ctx)
        return ScenarioResult(ok=bool(rows), rows=rows, pages=1)


class L4(_AutoScenario):
    """Embedded JSON-LD or state JSON (s7.4): existing
    `exhibitors_from_json`."""

    id = "L4"

    def applies(self, ctx: PageContext) -> float:
        from buyerintel.exhibitors.auto import detect_embeds

        embeds = detect_embeds(ctx.html)
        return 1.0 if (embeds["next_data"] or embeds["nuxt"] or embeds["ldjson"]) else 0.0

    def run(self, ctx: PageContext, *, max_pages: int) -> ScenarioResult:
        from buyerintel.exhibitors.auto import exhibitors_from_json

        found = exhibitors_from_json(ctx.html)
        rows = _collect(found, ctx)
        return ScenarioResult(ok=bool(rows), rows=rows, pages=1)


class L5(_AutoScenario):
    """Paginated by link or parameter (s7.4): the params strategy of
    `extract_with_ladder`, reusing `param_variants`; rows are only claimed
    when a parameter page ADDS new names (staged, as the existing code does).
    The per-page extraction runs L1 to L4 - today via `_extract_all`, which
    calls the same existing functions the L1 to L4 classes wrap."""

    id = "L5"

    def applies(self, ctx: PageContext) -> float:
        html = ctx.html or ""
        score = 0.0
        if re.search(r"rel=[\"']?next", html, re.I):
            score = max(score, 0.9)
        if re.search(r">?\s*(next|weiter|suivant|siguiente)\s*<?", html, re.I):
            score = max(score, 0.8)
        if re.search(r"[?&](page|p|pg|offset|start)=\d", html, re.I):
            score = max(score, 0.7)
        if re.search(r"pagination|next\s*page", html, re.I):
            score = max(score, 0.6)
        return score

    def run(self, ctx: PageContext, *, max_pages: int) -> ScenarioResult:
        from buyerintel.exhibitors.auto import param_variants

        notes: list[str] = []
        html = ctx.html
        staged_dicts = _extract_all(html, ctx.url)
        collected = _collect(staged_dicts, ctx)  # page-1 rows + seen update
        staged_seen = {d.get("name", "").casefold() for d in staged_dicts} | set(ctx.seen)
        added_new = False
        pages_count = 1
        for page in range(2, max_pages + 1):
            page_rows: list[dict] = []
            variant = ""
            for variant in param_variants(ctx.url, page):
                if ctx.fetch is None:
                    break
                try:
                    vhtml = ctx.fetch(variant)
                except Exception as exc:  # noqa: BLE001 - one bad variant
                    notes.append(f"param variant failed: {exc}")
                    continue
                if not vhtml or vhtml == html:
                    continue
                page_rows = _extract_all(vhtml, variant)
                if page_rows:
                    break
            fresh = [
                d for d in page_rows if (d.get("name") or "").strip().casefold() not in staged_seen
            ]
            if not fresh:
                break  # no new names -> the list ended
            added_new = True
            pages_count = page
            collected.extend(_collect(fresh, ctx, source_url=variant or None))
            if len(collected) >= MAX_ROWS:
                notes.append(f"stopped at the {MAX_ROWS} row cap")
                break
        if added_new:
            return ScenarioResult(ok=True, rows=collected, pages=pages_count, notes=notes)
        notes.append("param pages added no new rows - not a params list")
        return ScenarioResult(ok=False, rows=[], pages=1, notes=notes, error_class="parse_empty")


class L8(_AutoScenario):
    """XHR/JSON API behind the page (s7.4): existing
    `exhibitors_from_payload_json` maps the captured payloads. The browser
    capture and the Fetcher replay come with the rung-3 browser (M9.3.3)."""

    id = "L8"

    def applies(self, ctx: PageContext) -> float:
        text = _visible_text(ctx.html)
        scripts = len(_SCRIPT_RE.findall(ctx.html or ""))
        if len(text) < _JS_SHELL_CHARS and scripts >= 3:
            return 1.0
        return 0.0

    def run(self, ctx: PageContext, *, max_pages: int) -> ScenarioResult:
        from buyerintel.exhibitors.auto import exhibitors_from_payload_json

        if ctx.render is None:
            return ScenarioResult(
                ok=False,
                rows=[],
                pages=1,
                notes=["browser rung unavailable - the list loads via XHR"],
                error_class="needs_js",
            )
        out = ctx.render(ctx.url)
        rows: list[IntakeRow] = []
        for payload in out.json_payloads:
            rows.extend(
                _collect(
                    exhibitors_from_payload_json(payload), ctx, source_url=out.final_url or ctx.url
                )
            )
        if rows:
            return ScenarioResult(
                ok=True,
                rows=rows,
                pages=1,
                notes=[f"{len(out.json_payloads)} JSON payloads mapped"],
            )
        return ScenarioResult(
            ok=False,
            rows=[],
            pages=1,
            notes=["render produced no mappable JSON payloads"],
            error_class="parse_empty",
        )


class L12(_AutoScenario):
    """Embedded third-party exhibitor platform (s7.4): existing
    `detect_embeds`; the embed page's content is fetched and the inner
    scenarios run on it; the embed host is reported in `notes`."""

    id = "L12"

    def applies(self, ctx: PageContext) -> float:
        from buyerintel.exhibitors.auto import detect_embeds

        return 1.0 if detect_embeds(ctx.html)["iframes"] else 0.0

    def run(self, ctx: PageContext, *, max_pages: int) -> ScenarioResult:
        from buyerintel.exhibitors.auto import detect_embeds

        embeds = detect_embeds(ctx.html)
        notes: list[str] = [f"embeds: {', '.join(embeds['iframes'])}"]
        for src in embeds["iframes"][:5]:
            if ctx.fetch is None:
                break
            try:
                embed_html = ctx.fetch(src)
            except Exception as exc:  # noqa: BLE001 - one bad embed
                notes.append(f"embed fetch failed: {exc}")
                continue
            if not embed_html:
                continue
            rows = _collect(_extract_all(embed_html, src), ctx, source_url=src)
            if rows:
                return ScenarioResult(ok=True, rows=rows, pages=1, notes=notes)
        return ScenarioResult(ok=False, rows=[], pages=1, notes=notes, error_class="parse_empty")
