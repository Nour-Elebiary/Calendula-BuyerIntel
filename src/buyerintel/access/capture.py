"""access/capture.py - the capture tools (05_M10 section 13.1, task
M10.4.1; they feed section 9's detector fixtures and rule A4's live
captures).

`capture_page(session, url, *, rung=None, purpose=None, out=None,
note=None, log_path=None, now=)` fetches through the EXISTING
FetchLadder and saves:

- `page.html` - the HTML the rung saw (absent when the rung was
  blocked),
- `metadata.json` - URL, time, rung, proxy id, outcome, challenge (the
  ladder is not proxy-wired yet - proxy_id is None; the challenge
  detector is M10.4.3 - challenge is None until then),
- `screenshot.png` - ONLY with the browser rung (rung 3): a page_action
  closure saves it through the page (8.2's hook).

then appends ONE row to the capture log (`docs/M10_CAPTURE_LOG.md` by
default; the tests pass a tmp copy). `--rung N` means 'capture what
rung N sees' - FetchLadder.fetch's `only_rung=N` runs exactly that rung
and propagates its OWN BlockedError, recorded as outcome 'blocked'.

`serp_url(engine, query, ...)` builds a result-page URL from the
REPO'S OWN adapter templates (adapters/bing.py:23, yahoo_japan.py:21,
naver.py:21 - duckduckgo goes through the ddgs library and has no page
URL); `--country/--page` are RECORDED in the metadata + the log line,
not invented into the URLs (rule A4: no URL params from memory).

`capture_serp(...)` = serp_url + capture_page with the engine fields in
the metadata.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from buyerintel.config import PROJECT_ROOT
from buyerintel.timeutil import utcnow

log = logging.getLogger(__name__)

CAPTURE_LOG = Path("docs/M10_CAPTURE_LOG.md")

# the repo's own page-URL templates (search/adapters/*.py)
SERP_URLS = {
    "bing": "https://www.bing.com/search?q={query}&count={count}",
    "yahoo_japan": "https://search.yahoo.co.jp/search?p={query}",
    "naver": "https://search.naver.com/search.naver?query={query}",
}

_LOG_HEADER = ("| Date | Surface | URL or query | Tool | Rung | Proxy id "
               "| Outcome | Challenge | Note |\n"
               "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n")


def serp_url(engine: str, query: str, *, country: str | None = None,
             page: int | None = None) -> str:
    """One engine's result-page URL (the repo's own adapter templates).
    country/page are NOT invented into the URL - the caller records them
    in the metadata; an engine without a repo-documented page URL raises
    (rule A4: no URL formats from memory)."""
    template = SERP_URLS.get(engine)
    if template is None:
        raise ValueError(
            f"no repo-documented page-URL format for engine {engine!r} "
            f"(supported: {sorted(SERP_URLS)})")
    return template.format(query=quote(query), count=10)


def _screenshot_action(path: Path):
    """The rung-3 page_action that saves the screenshot (8.2's hook)."""

    def _action(page) -> None:
        try:
            page.screenshot(path=str(path))
        except Exception as exc:  # noqa: BLE001 - a screenshot is best effort
            log.warning("screenshot failed: %s", exc)

    return _action


def _ladder_config(rung: int | None) -> dict | None:
    """When a rung is forced, its flag must be ON (the ladder skips
    flagged-off rungs before the only_rung filter); everything else
    stays at the enrich.yaml defaults."""
    if rung is None:
        return None
    from buyerintel.enrich.fetch import RUNGS

    flags = {}
    for index, (_name, flag) in RUNGS.items():
        if flag:
            flags[flag] = (index == rung)
    return {"ladder": flags}


def _append_log(log_path: Path, row: dict) -> None:
    """One capture-log row (the A4 ledger). The header is written when
    the file is new."""
    from datetime import datetime as _dt

    from buyerintel.timeutil import as_utc

    when = row.get("captured_at")
    if isinstance(when, str):
        try:
            when = _dt.fromisoformat(when)
        except ValueError:
            when = None
    when = as_utc(when) or utcnow()
    line = ("| {date} | {surface} | {url} | {tool} | {rung} | {proxy} "
            "| {outcome} | {challenge} | {note} |\n").format(
        date=when.strftime("%Y-%m-%d"),
        surface=row.get("purpose") or "capture",
        url=row.get("url", ""),
        tool=row.get("tool", "capture-page"),
        rung=row.get("rung") if row.get("rung") is not None else "-",
        proxy=row.get("proxy_id") if row.get("proxy_id") is not None else "-",
        outcome=row.get("outcome") or "-",
        challenge=row.get("challenge") or "-",
        note=(row.get("note") or "").replace("|", "/")[:200])
    path = Path(log_path)
    is_new = not path.is_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        if is_new:
            fh.write(_LOG_HEADER)
        fh.write(line)


def capture_page(session, url: str, *, rung: int | None = None,
                 purpose: str | None = None, out: str | None = None,
                 note: str | None = None, log_path: Path | None = None,
                 now: datetime | None = None,
                 tool: str = "capture-page") -> dict:
    """One capture through the access layer (13.1). Returns the metadata
    dict (with the file paths under 'files'). Never raises for a BLOCKED
    fetch - the block is the capture's outcome; a missing --out parent
    is created."""
    now = now if now is not None else utcnow()
    out_dir = Path(out) if out else (
        PROJECT_ROOT / "data" / "captures" / now.strftime("%Y%m%d-%H%M%S"))
    out_dir.mkdir(parents=True, exist_ok=True)
    meta: dict = {"url": url, "captured_at": now.isoformat(), "rung": rung,
                  "proxy_id": None, "outcome": None, "challenge": None,
                  "purpose": purpose, "tool": tool, "note": note}
    page_action = None
    if rung is not None and rung >= 3:
        page_action = _screenshot_action(out_dir / "screenshot.png")
    try:
        from buyerintel.enrich.fetch import BlockedError, FetchLadder

        ladder = FetchLadder(session, config=_ladder_config(rung))
        result = ladder.fetch(url, only_rung=rung, page_action=page_action)
        (out_dir / "page.html").write_bytes(result.html.encode("utf-8"))
        meta["rung"] = result.rung
        meta["outcome"] = "ok"
    except BlockedError as exc:
        meta["outcome"] = "blocked"
        meta["rung"] = exc.rung if hasattr(exc, "rung") else rung
        detail = str(exc)[:200].replace("|", "/")
        meta["note"] = ((note or "") + (" " if note else "")
                        + f"blocked: {detail}").strip()
    html_path = out_dir / "page.html"
    meta["files"] = {"html": str(html_path) if html_path.is_file() else None,
                     "metadata": str(out_dir / "metadata.json"),
                     "screenshot": str(out_dir / "screenshot.png")
                     if (out_dir / "screenshot.png").is_file() else None}
    (out_dir / "metadata.json").write_text(
        json.dumps(meta, indent=2), encoding="utf-8")
    _append_log(log_path or (PROJECT_ROOT / CAPTURE_LOG), meta)
    return meta


def capture_serp(session, *, engine: str, query: str,
                 country: str | None = None, page: int | None = None,
                 rung: int | None = None, out: str | None = None,
                 note: str | None = None, log_path: Path | None = None,
                 now: datetime | None = None) -> dict:
    """13.1's capture-serp: the same capture for an engine's result
    page; the engine/query/country/page ride the metadata + the log
    line."""
    now = now if now is not None else utcnow()
    url = serp_url(engine, query, country=country, page=page)
    extra = (f"engine={engine} query={query!r} country={country} "
             f"page={page}")
    meta = capture_page(session, url, rung=rung,
                        purpose=f"serp:{engine}",
                        out=out, note=((note or "") + " " + extra).strip(),
                        log_path=log_path, now=now, tool="capture-serp")
    meta.update({"engine": engine, "query": query, "country": country,
                 "page": page})
    # rewrite the metadata with the final fields (the engine fields were
    # decided after the fetch; the log row already carries them in the note)
    if meta.get("files", {}).get("metadata"):
        Path(meta["files"]["metadata"]).write_text(
            json.dumps(meta, indent=2), encoding="utf-8")
    return meta
