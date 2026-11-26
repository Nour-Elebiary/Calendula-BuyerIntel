"""Door A scenarios (04_M9 s7.4, task M9.3.1).

The scenario interface: `ScenarioResult`, the `Scenario` protocol and
`PageContext`. The L2/L4/L5/L8/L12 classes WRAP the existing
`exhibitors/auto.py` functions unchanged (`exhibitors_from_cards`,
`exhibitors_from_json`, `exhibitors_from_payload_json`, `param_variants`,
`detect_embeds`) - their behavior and tests stay as they are.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from buyerintel.intake.core import IntakeRow

log = logging.getLogger(__name__)

MAX_ROWS = 5000  # s7.4 ladder safety cap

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
    fetch_bytes: Callable[[str], bytes] | None = None  # L11 downloads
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


def make_render(
    *, scrolls: int = 4, settle_seconds: float = 1.5,
    wait_selector: str | None = None
) -> Callable[..., RenderResult] | None:
    """The real PageContext.render (s7.8): a callable `render(url, *,
    actions)` wrapping the rung-3 StealthyFetcher call - JSON capture wired,
    `actions` (the caller's scroll/click loops) run as page_action, or the
    default scroll-and-click loops when no actions are given.

    Returns None when no browser stack is installed (s7.8): the runner
    attaches nothing and the scenarios report `needs_js` with the
    `browser unavailable; run: uv run scrapling install` note. A render that
    fails at runtime raises DynamicUnavailable (same note) - the ladder
    runner maps that to `needs_js`.
    """
    from buyerintel.exhibitors import dynamic

    if not dynamic.scrapling_available():
        return None

    def render(url: str, *, actions: Callable | None = None) -> RenderResult:
        html, payloads, final_url = dynamic.render_browser(
            url, actions=actions, scrolls=scrolls,
            settle_seconds=settle_seconds, wait_selector=wait_selector)
        return RenderResult(html=html, json_payloads=payloads,
                            final_url=final_url)

    return render


def visible_text(html: str) -> str:
    """Rough visible text: scripts and tags stripped (s7.7 shell check)."""
    return _TAG_RE.sub("", _SCRIPT_RE.sub("", html or ""))


# s7.4 L8 / s7.7: a page whose visible text is under 500 characters AND
# that carries many scripts is a JavaScript shell (a short static page is not)
JS_SHELL_CHARS = 500
JS_SHELL_SCRIPTS = 3


def is_js_shell(html: str) -> bool:
    """s7.7: static fetch returned a JavaScript shell."""
    return (len(visible_text(html or "").strip()) < JS_SHELL_CHARS
            and len(_SCRIPT_RE.findall(html or "")) >= JS_SHELL_SCRIPTS)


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
        if is_js_shell(ctx.html):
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


# ==================================================================
# M9.3.2: the new scenarios (L1, L3, L6, L7, L9, L10, L11, L13, D1-D3)
# ==================================================================


# scenarios the index/iteration scenarios (L6, L9, L13) run on a sub-page:
# the spec says "run L1 to L5 on each" - L1-L4 are available, L5 recursion
# is skipped (a sub-page does not restart pagination); a function because
# the classes are defined below
def _inner_scenarios() -> tuple:
    return (L1, L2, L3, L4)


def _run_inner(ctx: PageContext, html: str, url: str, *, max_pages: int) -> list[IntakeRow]:
    """Run the L1-L4 scenarios on a sub-page; the first with rows wins."""
    sub = PageContext(
        url=url,
        html=html,
        fetch=ctx.fetch,
        fetch_bytes=ctx.fetch_bytes,
        render=ctx.render,
        recipe=ctx.recipe,
        seen=ctx.seen,
    )
    for cls in _inner_scenarios():
        scenario = cls()
        try:
            if scenario.applies(sub) < 0.2:
                continue
            result = scenario.run(sub, max_pages=max_pages)
        except Exception as exc:  # noqa: BLE001 - one inner failure is not fatal
            log.warning("inner scenario %s failed on %s: %s", cls.id, url, exc)
            continue
        if result.ok and result.rows:
            return result.rows
    return []


def _el_text(el) -> str:
    """Full text of an element incl. nested markup (scrapling xpath)."""
    try:
        parts = el.xpath("string(.)")
    except Exception:  # noqa: BLE001 - parser quirk
        return (el.text or "").strip()
    return " ".join(str(p) for p in parts).strip() if parts else (el.text or "").strip()


class L1(_AutoScenario):
    """Static table (s7.4): >= 1 <table> with >= 5 body rows and a
    name/company/exhibitor header cell; header cells map to fields with
    the SAME role detector as Door C (detect_columns + rows_from_part)."""

    id = "L1"
    _NAME_HEADER_RE = re.compile(
        r"name|company|exhibitor|firma|unternehmen"
        r"|firm|supplier|aussteller",
        re.I,
    )

    def _tables(self, ctx: PageContext) -> list[tuple]:
        """(header_cells, body_rows) per table, or [] - via detect."""
        tables = []
        for table in ctx.selector.css("table"):
            trs = table.css("tr")
            if len(trs) < 6:  # header + >= 5 body rows
                continue
            header = [_el_text(c) for c in trs[0].css("th,td")]
            if not any(self._NAME_HEADER_RE.search(h or "") for h in header):
                continue
            body = [[_el_text(c) for c in tr.css("th,td")] for tr in trs[1:]]
            tables.append((header, body))
        return tables

    def applies(self, ctx: PageContext) -> float:
        try:
            return 1.0 if self._tables(ctx) else 0.0
        except Exception:  # noqa: BLE001 - detection never raises
            return 0.0

    def run(self, ctx: PageContext, *, max_pages: int) -> ScenarioResult:
        from buyerintel.imports.detect import detect_columns
        from buyerintel.imports.reader import SheetPart
        from buyerintel.imports.rows import rows_from_part
        from buyerintel.intake.config import load_intake_config

        config = load_intake_config()
        all_rows: list[IntakeRow] = []
        for index, (header, body) in enumerate(self._tables(ctx)):
            part = SheetPart(
                sheet=f"table{index}",
                label=f"{ctx.url}#table{index}",
                header_row=1,
                header=header,
                rows=body,
            )
            proposal = detect_columns(part, config=config)
            result = rows_from_part(part, proposal)
            all_rows.extend(result.rows)
        return ScenarioResult(ok=bool(all_rows), rows=all_rows, pages=1)


class L3(_AutoScenario):
    """Plain list (s7.4): <ul>/<ol> with >= 8 <li> of short text and links;
    the <li> text is the name, the link is the profile."""

    id = "L3"

    def applies(self, ctx: PageContext) -> float:
        try:
            items = ctx.selector.css("li")
        except Exception:  # noqa: BLE001 - detection never raises
            return 0.0
        short_linked = [li for li in items if 0 < len(_el_text(li)) <= 80 and li.css("a")]
        return 1.0 if len(short_linked) >= 8 else 0.0

    def run(self, ctx: PageContext, *, max_pages: int) -> ScenarioResult:
        from urllib.parse import urljoin

        rows: list[IntakeRow] = []
        for li in ctx.selector.css("li"):
            text = _el_text(li)
            if not (0 < len(text) <= 80):
                continue
            link = li.css("a[href]")
            profile = urljoin(ctx.url, link[0].attrib.get("href", "")) if link else None
            if not text or text.strip().casefold() in ctx.seen:
                continue
            ctx.seen.add(text.strip().casefold())
            rows.append(IntakeRow(name=text.strip(), profile_url=profile, source_url=ctx.url))
        return ScenarioResult(ok=bool(rows), rows=rows, pages=1)


class L6(_AutoScenario):
    """Alphabet or category index (s7.4): a row of single letters A-Z (or
    0-9) as links, or category links; every link is visited and L1-L5 run
    on each."""

    id = "L6"
    _LETTER_RE = re.compile(r"^[a-z0-9]$", re.I)

    def applies(self, ctx: PageContext) -> float:
        try:
            links = ctx.selector.css("a[href]")
        except Exception:  # noqa: BLE001 - detection never raises
            return 0.0
        letters = [a for a in links if self._LETTER_RE.match(_el_text(a) or "")]
        if len(letters) >= 10:
            return 1.0
        return 0.0

    def run(self, ctx: PageContext, *, max_pages: int) -> ScenarioResult:
        from urllib.parse import urljoin

        if ctx.fetch is None:
            return ScenarioResult(
                ok=False, rows=[], pages=1, notes=["no fetch callable"], error_class="network"
            )
        notes: list[str] = []
        all_rows: list[IntakeRow] = []
        visited = 0
        links = [
            urljoin(ctx.url, a.attrib.get("href", ""))
            for a in ctx.selector.css("a[href]")
            if self._LETTER_RE.match(_el_text(a) or "")
        ]
        for url in links:
            try:
                page_html = ctx.fetch(url)
            except Exception as exc:  # noqa: BLE001 - one letter failing
                notes.append(f"{url}: {exc}")
                continue
            visited += 1
            if not page_html:
                continue
            all_rows.extend(_run_inner(ctx, page_html, url, max_pages=max_pages))
        if not all_rows:
            notes.append("letter pages produced no rows")
            return ScenarioResult(
                ok=False, rows=[], pages=visited, notes=notes, error_class="parse_empty"
            )
        return ScenarioResult(ok=True, rows=all_rows, pages=visited, notes=notes)


class L7(_AutoScenario):
    """Infinite scroll or Load more (s7.4): < 10 candidates and a button
    matching load more/show more/mehr/voir plus. The browser rung scrolls
    to the bottom and clicks until the item count stays stable for 2
    rounds or `max_scroll_rounds`; the loop lives in the page_action
    callable (s7.8), tested with a fake page - the real browser wiring is
    M9.3.3."""

    id = "L7"
    _BUTTON_RE = re.compile(r"load more|show more|mehr|voir plus|more", re.I)
    _DEFAULT_COUNT = "document.querySelectorAll('.card,.item,.ex-card,li').length"
    _DEFAULT_BUTTON = "button"

    def _buttons(self, ctx: PageContext) -> list:
        try:
            return [
                b
                for b in ctx.selector.css("button,a[role=button]")
                if self._BUTTON_RE.search(_el_text(b) or "")
            ]
        except Exception:  # noqa: BLE001 - detection never raises
            return []

    def applies(self, ctx: PageContext) -> float:
        if not self._buttons(ctx):
            return 0.0
        candidates = len(ctx.selector.css(".card,.item,.ex-card,li"))
        return 1.0 if candidates < 10 else 0.0

    def run(
        self, ctx: PageContext, *, max_pages: int, max_scroll_rounds: int = 40
    ) -> ScenarioResult:
        if ctx.render is None:
            return ScenarioResult(
                ok=False,
                rows=[],
                pages=1,
                notes=["browser unavailable; run: uv run scrapling install"],
                error_class="needs_js",
            )
        buttons = self._buttons(ctx)
        button_selector = "button" if buttons else self._DEFAULT_BUTTON

        def action(page):
            stable = 0
            last = -1
            for _ in range(max_scroll_rounds):
                count = int(page.evaluate(self._DEFAULT_COUNT) or 0)
                if count == last:
                    stable += 1
                    if stable >= 2:
                        break
                else:
                    stable = 0
                last = count
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                try:
                    page.click(button_selector)
                except Exception:  # noqa: BLE001 - button gone: done
                    break

        out = ctx.render(ctx.url, actions=action)
        rows = _run_inner(ctx, out.html, out.final_url or ctx.url, max_pages=max_pages)
        if not rows:
            rows = _collect(_extract_all(out.html, out.final_url or ctx.url), ctx)
        return ScenarioResult(
            ok=bool(rows), rows=rows, pages=1, notes=["scroll/click loop finished"]
        )


class L9(_AutoScenario):
    """Filter iteration (s7.4): country/category filter links with a
    result-cap notice; filter values are visited one at a time (country
    first) and L1-L8 run per value; rows are unioned."""

    id = "L9"
    _CAP_RE = re.compile(
        r"showing (the )?first \d+|of \d+,?\d* results"
        r"|\d+,?\d* results",
        re.I,
    )
    _FILTER_RE = re.compile(r"[?&](country|category|industry|sector)=")

    def _filter_links(self, ctx: PageContext) -> list[tuple[str, str]]:
        """(dimension, absolute url) pairs; country first."""
        from urllib.parse import urljoin

        pairs: list[tuple[str, str]] = []
        for a in ctx.selector.css("a[href]"):
            href = a.attrib.get("href", "")
            match = self._FILTER_RE.search(href)
            if match:
                pairs.append((match.group(1).lower(), urljoin(ctx.url, href)))
        pairs.sort(key=lambda pair: 0 if pair[0] == "country" else 1)
        return pairs

    def applies(self, ctx: PageContext) -> float:
        if not self._filter_links(ctx):
            return 0.0
        return 1.0 if self._CAP_RE.search(ctx.html or "") else 0.0

    def run(self, ctx: PageContext, *, max_pages: int) -> ScenarioResult:
        from buyerintel.exhibitors.auto import exhibitors_from_payload_json

        if ctx.fetch is None:
            return ScenarioResult(
                ok=False, rows=[], pages=1, notes=["no fetch callable"], error_class="network"
            )
        all_rows: list[IntakeRow] = []
        for _dimension, url in self._filter_links(ctx):
            try:
                page_html = ctx.fetch(url)
            except Exception as exc:  # noqa: BLE001 - one value failing
                log.warning("filter page %s failed: %s", url, exc)
                continue
            if not page_html:
                continue
            rows = _run_inner(ctx, page_html, url, max_pages=max_pages)
            if not rows:
                # an XHR-fed filter page: try payload mapping on the html
                payload_rows = exhibitors_from_payload_json(page_html)
                rows = _collect(payload_rows, ctx, source_url=url)
            all_rows.extend(rows)
        return ScenarioResult(ok=bool(all_rows), rows=all_rows, pages=1)


class L10(_AutoScenario):
    """Sitemap-driven profiles (s7.4): a sitemap (or sitemap index) with
    >= 20 profile URLs; one thin IntakeRow per URL so the router sends
    them to PROFILE_FOLLOW; up to `max_profiles` per run."""

    id = "L10"
    _PROFILE_RE = re.compile(r"company|exhibitor|member|profile|supplier", re.I)

    def _sitemap_urls(self, ctx: PageContext) -> list[str]:
        return re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", ctx.html or "", re.I)

    def applies(self, ctx: PageContext) -> float:
        urls = self._sitemap_urls(ctx)
        if "<urlset" in (ctx.html or "").lower() or "<sitemapindex" in (ctx.html or "").lower():
            return 1.0 if len(urls) >= 20 else 0.0
        return 0.0

    def run(self, ctx: PageContext, *, max_pages: int, max_profiles: int = 5000) -> ScenarioResult:
        urls = [u for u in self._sitemap_urls(ctx) if self._PROFILE_RE.search(u)]
        if len(urls) < 20:
            return ScenarioResult(
                ok=False,
                rows=[],
                pages=1,
                notes=["fewer than 20 profile URLs"],
                error_class="no_list",
            )
        rows: list[IntakeRow] = []
        for url in urls[:max_profiles]:
            slug = url.rstrip("/").rsplit("/", 1)[-1]
            name = re.sub(r"[-_]+", " ", slug).strip().title()
            if not name or name.casefold() in ctx.seen:
                continue
            ctx.seen.add(name.casefold())
            rows.append(IntakeRow(name=name, profile_url=url, source_url=ctx.url))
        return ScenarioResult(ok=bool(rows), rows=rows, pages=1)


class L11(_AutoScenario):
    """Downloadable list (s7.4): a link to .xlsx/.xls/.csv (or a PDF whose
    text contains Exhibitor/Member/Directory); .csv/.xlsx are handed to
    Door C's parser with label `file-link:<host>`; a PDF needs a text
    extractor (pypdf/pdftotext) - without one the result is `unverified`
    and skipped."""

    id = "L11"
    _FILE_RE = re.compile(r"\.(csv|xlsx|xls|pdf)([?#]|$)", re.I)

    def _file_links(self, ctx: PageContext) -> list[str]:
        from urllib.parse import urljoin

        return [
            urljoin(ctx.url, a.attrib.get("href", ""))
            for a in ctx.selector.css("a[href]")
            if self._FILE_RE.search(a.attrib.get("href", ""))
        ]

    def applies(self, ctx: PageContext) -> float:
        try:
            return 1.0 if self._file_links(ctx) else 0.0
        except Exception:  # noqa: BLE001 - detection never raises
            return 0.0

    def run(
        self, ctx: PageContext, *, max_pages: int, max_bytes: int = 25 * 1024 * 1024
    ) -> ScenarioResult:
        from buyerintel.imports.detect import detect_columns
        from buyerintel.imports.reader import read_file
        from buyerintel.imports.rows import rows_from_part
        from buyerintel.intake.config import load_intake_config

        if ctx.fetch_bytes is None:
            return ScenarioResult(
                ok=False, rows=[], pages=1, notes=["no download callable"], error_class="network"
            )
        config = load_intake_config()
        host = ctx.url.split("://", 1)[-1].split("/", 1)[0]
        for url in self._file_links(ctx)[:5]:
            suffix = url.split("?", 1)[0].rsplit(".", 1)[-1].lower()
            try:
                data = ctx.fetch_bytes(url)
            except Exception as exc:  # noqa: BLE001 - one file failing
                log.warning("download %s failed: %s", url, exc)
                continue
            if not data or len(data) > max_bytes:
                continue
            if suffix == "pdf":
                import importlib.util

                if importlib.util.find_spec("pypdf") is None:
                    return ScenarioResult(
                        ok=False,
                        rows=[],
                        pages=1,
                        notes=["pdf text extraction unavailable - unverified"],
                    )
                return ScenarioResult(
                    ok=False, rows=[], pages=1, notes=["pdf parsing not implemented - unverified"]
                )
            # .csv/.xlsx: Door C's parser (section 9)
            import tempfile

            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / f"download.{suffix}"
                path.write_bytes(data)
                parts = read_file(path)
                rows: list[IntakeRow] = []
                for part in parts:
                    part.label = f"file-link:{host}"
                    proposal = detect_columns(part, config=config)
                    result = rows_from_part(part, proposal)
                    rows.extend(result.rows)
            if rows:
                return ScenarioResult(ok=True, rows=rows, pages=1, notes=[f"parsed {url}"])
        return ScenarioResult(
            ok=False,
            rows=[],
            pages=1,
            notes=["no downloadable list parsed"],
            error_class="parse_empty",
        )


class L13(_AutoScenario):
    """Shadow DOM or iframe content (s7.4): the cards exist only inside an
    iframe (or a shadow root, browser rung M9.3.3 with pierce_shadow); for
    an iframe the src is taken and the ladder runs on that URL."""

    id = "L13"

    def _iframes(self, ctx: PageContext) -> list[str]:
        from buyerintel.exhibitors.auto import detect_embeds

        return detect_embeds(ctx.html)["iframes"]

    def applies(self, ctx: PageContext) -> float:
        try:
            iframes = self._iframes(ctx)
        except Exception:  # noqa: BLE001 - detection never raises
            return 0.0
        if not iframes:
            return 0.0
        # the cards must NOT be visible in the main document
        candidates = len(ctx.selector.css(".card,.item,.ex-card,li"))
        return 1.0 if candidates < 10 else 0.0

    def run(self, ctx: PageContext, *, max_pages: int) -> ScenarioResult:
        if ctx.fetch is None:
            return ScenarioResult(
                ok=False, rows=[], pages=1, notes=["no fetch callable"], error_class="network"
            )
        for src in self._iframes(ctx)[:5]:
            try:
                embed_html = ctx.fetch(src)
            except Exception as exc:  # noqa: BLE001 - one iframe failing
                log.warning("iframe %s failed: %s", src, exc)
                continue
            if not embed_html:
                continue
            rows = _run_inner(ctx, embed_html, src, max_pages=max_pages)
            if rows:
                return ScenarioResult(ok=True, rows=rows, pages=1)
        return ScenarioResult(
            ok=False,
            rows=[],
            pages=1,
            notes=["iframe content produced no rows"],
            error_class="parse_empty",
        )


# ---------------------------------------------------- detail-page scenarios


class D1(_AutoScenario):
    """Generic profile page (s7.4)."""

    id = "D1"
    _WEBSITE_LABEL_RE = re.compile(r"website|web|homepage|url|www", re.I)
    _ADDRESS_LABEL_RE = re.compile(
        r"address|anschrift|adresse|location"
        r"|ort",
        re.I,
    )
    _PRODUCTS_HEADING_RE = re.compile(
        r"products|categories|range|produkte"
        r"|sortiment",
        re.I,
    )
    _SOCIAL_RE = re.compile(
        r"linkedin\.com|facebook\.com|instagram\.com"
        r"|x\.com|twitter\.com|youtube\.com|tiktok\.com",
        re.I,
    )
    _EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[A-Za-z]{2,}")
    _PHONE_RE = re.compile(r"tel:\+?[\d\s()+-]{7,}")
    _DOMAIN_TEXT_RE = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$", re.I)

    def applies(self, ctx: PageContext) -> float:
        try:
            if not ctx.selector.css("h1"):
                return 0.0
        except Exception:  # noqa: BLE001 - detection never raises
            return 0.0
        html = ctx.html or ""
        return (
            1.0
            if (self._WEBSITE_LABEL_RE.search(html) or "mailto:" in html or "tel:" in html)
            else 0.0
        )

    def run(self, ctx: PageContext, *, max_pages: int) -> ScenarioResult:
        from buyerintel.intake.normalize import normalize_website

        sel = ctx.selector
        source_host = ctx.url.split("://", 1)[-1].split("/", 1)[0].removeprefix("www.")
        row = IntakeRow(name="")
        headings = sel.css("h1")
        row.name = _el_text(headings[0]) if headings else ""
        if not row.name and sel.css("title"):
            row.name = _el_text(sel.css("title")[0])

        non_company = {
            "facebook.com",
            "linkedin.com",
            "instagram.com",
            "x.com",
            "twitter.com",
            "youtube.com",
            "tiktok.com",
        }
        for block in sel.css("div,section,footer,aside,p,td"):
            text = _el_text(block)
            if not self._WEBSITE_LABEL_RE.search(text):
                continue
            for a in block.css("a[href]"):
                href = a.attrib.get("href", "")
                if href.startswith(("mailto:", "tel:")):
                    continue
                host = (
                    href.split("://", 1)[-1].split("/", 1)[0].removeprefix("www.")
                    if "://" in href
                    else ""
                )
                anchor = _el_text(a)
                if not host:
                    if self._DOMAIN_TEXT_RE.match(anchor or ""):
                        host = anchor
                    else:
                        continue
                if host == source_host or host in non_company:
                    continue
                domain, full_url, _ = normalize_website(
                    href if "://" in href else f"https://{host}", non_company
                )
                if domain:
                    row.website = full_url
                    break
            if row.website:
                break

        row.emails = [
            href.split(":", 1)[1]
            for href in [a.attrib.get("href", "") for a in sel.css("a[href]")]
            if href.startswith("mailto:")
        ]
        if not row.emails:
            row.emails = self._EMAIL_RE.findall(
                sel.css("body")[0] and _el_text(sel.css("body")[0]) or ""
            )
        row.phones = [
            href.split(":", 1)[1]
            for href in [a.attrib.get("href", "") for a in sel.css("a[href]")]
            if href.startswith("tel:")
        ]
        if not row.phones:
            import phonenumbers

            body_text = _el_text(sel.css("body")[0]) if sel.css("body") else ""
            for match in phonenumbers.PhoneNumberMatcher(body_text, None):
                digits = re.sub(r"\D", "", str(match.number.national_number))
                if len(digits) >= 7:
                    row.phones.append(str(match.number.national_number))

        _ADDRESS_VALUE_RE = re.compile(
            r"(?:address|anschrift|adresse|location|ort)\s*[:\-]?\s*"
            r"([^\n]{5,160})",
            re.I,
        )
        _ADDRESS_STOP_RE = re.compile(
            r"https?://|www\.|linkedin\.com|facebook\.com|instagram\.com"
            r"|youtube\.com|tiktok\.com|x\.com|twitter\.com|[\w.+-]+@"
            r"|\bproducts\b|\bcategories\b|\brange\b",
            re.I,
        )
        body = sel.css("body")
        body_text = _el_text(body[0]) if body else ""
        match = _ADDRESS_VALUE_RE.search(body_text)
        if match:
            candidate = _ADDRESS_STOP_RE.split(match.group(1))[0]
            candidate = candidate.strip(" ,.-")
            if len(candidate) >= 5 and any(ch.isdigit() for ch in candidate):
                row.address = candidate

        for heading in sel.css("h1,h2,h3,h4"):
            if self._PRODUCTS_HEADING_RE.search(_el_text(heading) or ""):
                products = []
                for sibling in heading.xpath("following-sibling::ul//li"):
                    products.append(_el_text(sibling))
                if products:
                    row.products_text = ", ".join(products)
                    break

        for a in sel.css("a[href]"):
            href = a.attrib.get("href", "")
            if self._SOCIAL_RE.search(href):
                row.social_urls.append(href)

        if not row.name:
            return ScenarioResult(
                ok=False,
                rows=[],
                pages=1,
                notes=["no name on the profile page"],
                error_class="parse_empty",
            )
        return ScenarioResult(ok=True, rows=[row], pages=1)


class D2(_AutoScenario):
    """Detail page with JSON-LD (s7.4): Organization/LocalBusiness first
    (name, url, telephone, email, address, sameAs), D1 fallback."""

    id = "D2"

    def applies(self, ctx: PageContext) -> float:
        from buyerintel.exhibitors.auto import detect_embeds

        return 1.0 if detect_embeds(ctx.html)["ldjson"] else 0.0

    def run(self, ctx: PageContext, *, max_pages: int) -> ScenarioResult:
        result = D1().run(ctx, max_pages=max_pages)
        row = result.rows[0] if result.rows else IntakeRow(name="")
        import json as _json

        for script in ctx.selector.css("script[type='application/ld+json']"):
            try:
                data = _json.loads(_el_text(script))
            except ValueError:
                continue
            if not isinstance(data, dict):
                continue
            if data.get("@type") not in ("Organization", "LocalBusiness", "Corporation"):
                continue
            if data.get("name"):
                row.name = str(data["name"]).strip()
            if data.get("url"):
                row.website = str(data["url"])
            if data.get("telephone"):
                row.phones.insert(0, str(data["telephone"]))
            if data.get("email"):
                row.emails.insert(0, str(data["email"]))
            address = data.get("address")
            if isinstance(address, dict):
                row.address = (
                    ", ".join(
                        str(address.get(k))
                        for k in ("streetAddress", "postalCode")
                        if address.get(k)
                    )
                    or None
                )
                row.city = address.get("addressLocality")
            elif isinstance(address, str):
                row.address = address
            for social in data.get("sameAs") or []:
                if social not in row.social_urls:
                    row.social_urls.append(str(social))
            return ScenarioResult(ok=bool(row.name), rows=[row], pages=1)
        return result


class D3(_AutoScenario):
    """Detail page loaded by XHR (s7.4): browser rung, capture JSON as in
    L8, map the object with the same field detector."""

    id = "D3"

    def applies(self, ctx: PageContext) -> float:
        return L8().applies(ctx)

    def run(self, ctx: PageContext, *, max_pages: int) -> ScenarioResult:
        from buyerintel.exhibitors.auto import exhibitors_from_payload_json

        if ctx.render is None:
            return ScenarioResult(
                ok=False,
                rows=[],
                pages=1,
                notes=["browser unavailable; run: uv run scrapling install"],
                error_class="needs_js",
            )
        out = ctx.render(ctx.url)
        for payload in out.json_payloads:
            found = exhibitors_from_payload_json(payload)
            if not found:
                continue
            # the same field detector as Door C on the extracted dict
            from buyerintel.imports.detect import detect_columns
            from buyerintel.imports.reader import SheetPart
            from buyerintel.imports.rows import rows_from_part
            from buyerintel.intake.config import load_intake_config

            headers = list(found[0].keys())
            body = [[str(d.get(h) or "") for h in headers] for d in found]
            part = SheetPart(
                sheet="payload", label=ctx.url, header_row=1, header=headers, rows=body
            )
            proposal = detect_columns(part, config=load_intake_config())
            result = rows_from_part(part, proposal)
            rows = result.rows or [_to_intake_row(d, ctx.url, ctx) for d in found]
            for r in rows:
                if r.source_url is None:
                    r.source_url = out.final_url or ctx.url
            return ScenarioResult(ok=bool(rows), rows=rows, pages=1)
        return ScenarioResult(
            ok=False,
            rows=[],
            pages=1,
            notes=["render produced no mappable JSON payloads"],
            error_class="parse_empty",
        )


# ------------------------------------------------------- s7.4 the ladder


# Cheap-scenario cost (ties in applies() run cheap, HTTP-only scenarios first):
# DOM-only < sub-page fetches < downloads < browser rungs.
_SCENARIO_COST = {
    "L1": 0, "L3": 1, "L2": 2, "L4": 3, "L12": 4,
    "L5": 5, "L6": 6, "L9": 7, "L10": 8, "L11": 9,
    "L7": 10, "L8": 11, "L13": 12,
}

SCENARIOS: tuple[Scenario, ...] = (
    L1(), L3(), L2(), L4(), L12(), L5(), L6(), L9(), L10(), L11(), L7(), L8(), L13(),
)

_APPLY_THRESHOLD = 0.2  # s7.7 no_list: no scenario scored ABOVE 0.2


@dataclass
class LadderReport:
    """What one ladder run returns (s7.4)."""

    winner: str | None               # the scenario id that produced the rows
    result: ScenarioResult           # the winner's, or the best partial
    attempts: list[dict]             # scrape_run.attempts entries
    error_class: str | None = None   # s7.7 class when nothing won
    applied: int = 0                 # scenarios that ran (applies > 0.2)


def run_ladder(
    ctx: PageContext,
    *,
    min_rows: int = 5,
    max_pages: int = 50,
    max_scroll_rounds: int = 40,
    recipe: dict | None = None,
    scenarios: tuple[Scenario, ...] | None = None,
) -> LadderReport:
    """Run the list-page scenarios (s7.4): `applies()` for every scenario,
    then run them in descending score order - cheap, HTTP-only scenarios
    first when scores tie - stopping at the first scenario that returns at
    least `min_rows` rows. A recipe's `scenarios:` list overrides the
    order (those run first, in the listed order). Every attempt is
    recorded for `scrape_run.attempts`; when nothing wins, the best
    partial result (most rows) is kept and the s7.7 error class is set
    (first match in the table's order: blocked, needs_js, network,
    timeout, no_list, parse_empty)."""
    import time as _time

    pool = list(scenarios if scenarios is not None else SCENARIOS)
    if recipe and recipe.get("scenarios"):
        wanted = [str(s).upper() for s in recipe["scenarios"]]
        pool = ([s for s in pool if s.id in wanted]
                + [s for s in pool if s.id not in wanted])

    scored = []
    for scenario in pool:
        try:
            score = float(scenario.applies(ctx) or 0.0)
        except Exception as exc:  # noqa: BLE001 - detection never raises
            log.warning("scenario %s applies() failed: %s",
                        getattr(scenario, "id", "?"), exc)
            score = 0.0
        scored.append((-score, _SCENARIO_COST.get(scenario.id, 99),
                       scenario.id, scenario, score))
    scored.sort(key=lambda entry: (entry[0], entry[1]))

    attempts: list[dict] = []
    classes: list[str] = []
    best: ScenarioResult | None = None
    applied = 0
    for _neg, _cost, sid, scenario, score in scored:
        if score <= _APPLY_THRESHOLD:
            continue
        applied += 1
        started = _time.monotonic()
        try:
            if sid == "L7":
                result = scenario.run(ctx, max_pages=max_pages,
                                      max_scroll_rounds=max_scroll_rounds)
            else:
                result = scenario.run(ctx, max_pages=max_pages)
        except Exception as exc:  # noqa: BLE001 - one scenario never stops the ladder
            log.exception("scenario %s crashed on %s", sid, ctx.url)
            result = ScenarioResult(
                ok=False, rows=[], pages=1,
                notes=[f"{type(exc).__name__}: {exc}"], error_class="unknown")
        attempts.append({
            "scenario": sid, "ok": result.ok, "rows": len(result.rows),
            "ms": int((_time.monotonic() - started) * 1000),
            "http_status": result.http_status,
            "error": (result.error_class
                      or ("; ".join(result.notes) if result.notes else "")) or "",
        })
        if result.error_class and result.error_class not in classes:
            classes.append(result.error_class)
        if len(result.rows) >= min_rows:
            return LadderReport(winner=sid, result=result, attempts=attempts,
                                error_class=None, applied=applied)
        if best is None or len(result.rows) > len(best.rows):
            best = result

    error_class = None
    for candidate in ("blocked", "needs_js", "network", "timeout"):
        if candidate in classes:
            error_class = candidate
            break
    if error_class is None:
        error_class = "no_list" if applied == 0 else "parse_empty"
    if best is None:
        best = ScenarioResult(ok=False, rows=[], pages=0,
                              notes=["no scenario applied"],
                              error_class=error_class)
    # winner=None: nothing reached min_rows - best holds the best partial
    return LadderReport(winner=None, result=best, attempts=attempts,
                        error_class=error_class, applied=applied)
