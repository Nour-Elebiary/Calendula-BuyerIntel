"""access/webshare.py - the Webshare proxy sync (05_M10 section 17.4,
task M10.A.4).

`proxy-sync-webshare`: with `webshare_api_key`, page through the
proxy list endpoint (mode `direct`), build
`http://username:password@proxy_address:port` entries for VALID
proxies, write them to `data/proxies.webshare.txt` (git-ignored,
read as one more file by the proxy loader - config/access.yaml's
proxies.files), tag `kind=datacenter source=webshare` and the
bandwidth budget tag (`budget=webshare` -> the budgets.webshare
block in the same config), and sync into the proxy table.

The API (CONFIRMED from the Webshare API docs
apidocs.webshare.io/proxy-list/list, opened 2026-12-03; the
unauthenticated 401 captured live 2026-12-03):
- GET <base>/api/v2/proxy/list/?mode=direct&page=N&page_size=S
- Header: `Authorization: Token <key>` (Token, NOT raw, NOT Bearer)
- Response: {count, next, previous, results: [{id, username,
  password, proxy_address, port, valid, last_verification,
  country_code, city_name, ...}]}; pagination follows `next` (a full
  URL) up to max_pages.
- Direct mode: connect via proxy_address:port with username/password.

A3: the credentials are written ONLY to the file (gitignored); a
log line carries counts and the masked display; the proxy table
keeps url_hash + display (sync_file_proxies), never a password.
"""
from __future__ import annotations

import logging
from pathlib import Path

import httpx

from buyerintel.access.proxies import parse_proxy_line, sync_file_proxies
from buyerintel.config import DATA_DIR, PROJECT_ROOT, get_secret

log = logging.getLogger(__name__)

WEBSHARE_BASE = "https://proxy.webshare.io"
WEBSHARE_DEST = DATA_DIR / "proxies.webshare.txt"
PAGE_SIZE = 25
MAX_PAGES = 40            # the free plan has 10; a safety cap

# the per-line tags of the task (kind + source + the bandwidth budget tag)
WEBSHARE_LINE_TAGS = {"kind": "datacenter", "source": "webshare",
                      "budget": "webshare"}


class WebshareError(Exception):
    """The Webshare API failed (401 etc.) - the message is clear and
    carries NO key (A3)."""


def get_webshare_key() -> str | None:
    return get_secret("webshare_api_key")


def fetch_webshare_proxies(*, key: str, base: str | None = None,
                           get=None, page_size: int = PAGE_SIZE,
                           max_pages: int = MAX_PAGES) -> list[dict]:
    """Page through the proxy list endpoint (mode `direct`), following
    the `next` marker up to max_pages. Returns the RAW result dicts
    (the caller filters `valid`). 401 -> WebshareError with a clear
    message that never echoes the key (A3)."""
    base = (base or WEBSHARE_BASE).rstrip("/")
    if get is None:
        def get(url: str, headers: dict, timeout: float) -> httpx.Response:
            return httpx.get(url, headers=headers, timeout=timeout)
    results: list[dict] = []
    page = 1
    while page <= max_pages:
        url = (f"{base}/api/v2/proxy/list/"
               f"?mode=direct&page={page}&page_size={page_size}")
        resp = get(url, {"Authorization": f"Token {key}"}, 30.0)
        if resp.status_code == 401:
            raise WebshareError(
                "webshare 401: authentication failed - check "
                "webshare_api_key (config/secrets.yaml, setup-keys)")
        if resp.status_code != 200:
            raise WebshareError(
                f"webshare HTTP {resp.status_code} on the proxy list")
        data = resp.json()
        results.extend(data.get("results") or [])
        nxt = data.get("next")
        if not nxt:
            break
        page += 1
    return results


def build_webshare_entry(result: dict):
    """One ProxyEntry from a Webshare result - VALID proxies only
    (valid=False and a null proxy_address are skipped -> None). The
    entry's tags: kind=datacenter source=webshare budget=webshare;
    country from country_code."""
    if not (result or {}).get("valid"):
        return None
    address = result.get("proxy_address")
    port = result.get("port")
    username = result.get("username")
    password = result.get("password")
    if not address or not port or not username or not password:
        return None
    tags = dict(WEBSHARE_LINE_TAGS)
    line = (f"http://{username}:{password}@{address}:{int(port)} "
            + " ".join(f"{k}={v}" for k, v in tags.items()))
    if result.get("country_code"):
        line += f" country={result['country_code']}"
        tags["country"] = result["country_code"]
    entry = parse_proxy_line(line)
    return entry


def write_webshare_file(path: Path, entries: list) -> int:
    """One proxy per line (section 5's format) - the FILE carries the
    credentials (that is its purpose; the file is git-ignored). LF,
    no BOM. Returns the written count."""
    lines = [e.raw_url + " " + " ".join(
        f"{k}={v}" for k, v in e.tags.items() if k != "country")
        + (f" country={e.country}" if e.country else "")
        for e in entries if e is not None]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(("\n".join(lines) + ("\n" if lines else ""))
                     .encode("utf-8"))
    return len(lines)


def sync_webshare(session, *, key: str | None = None,
                  dest: Path | None = None, base: str | None = None,
                  get=None, page_size: int = PAGE_SIZE,
                  max_pages: int = MAX_PAGES,
                  other_files: list[Path] | None = None) -> dict:
    """The sync: fetch (valid only), write data/proxies.webshare.txt,
    then sync_file_proxies over the COMBINED files (the webshare file
    + config/proxies.txt) - sync_file_proxies marks file-sourced rows
    absent from the given entries as dead, so the OTHER files' entries
    must be included or they would be killed. Commits (via
    sync_file_proxies)."""
    key = key if key is not None else get_webshare_key()
    dest = dest or WEBSHARE_DEST
    if not key:
        return {"skipped": "no webshare_api_key"}
    results = fetch_webshare_proxies(key=key, base=base, get=get,
                                     page_size=page_size,
                                     max_pages=max_pages)
    entries = [e for e in (build_webshare_entry(r) for r in results)
               if e is not None]
    written = write_webshare_file(dest, entries)
    other_files = (other_files if other_files is not None
                   else [PROJECT_ROOT / "config" / "proxies.txt"])
    from buyerintel.access.proxies import read_proxy_file

    combined: list = []
    for path in other_files:
        combined.extend(read_proxy_file(path))
    combined.extend(entries)
    stats = sync_file_proxies(session, combined)
    log.info("webshare sync: %d results, %d valid written, %s",
             len(results), written, stats)
    return {"fetched": len(results), "written": written, "sync": stats}
