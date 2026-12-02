"""access/proxies.py - proxy loaders (05_M10 sections 5 + 6 + 7.1, task
M10.2.1).

Three sources, one row shape (`db.models.Proxy`):

- FILE (`sync_file_proxies`): `config/proxies.txt` lines, format per
  section 5 - `scheme://[user:pass@]host:port` (schemes http, https,
  socks5), optional space-separated tags (`country=DE kind=residential`),
  `#` starts a comment. Entries are upserted by url_hash; file-sourced
  entries that disappear from the file become `dead` (and revive when
  they return). Health checks (M10.2.2) re-test dead entries.
- GATEWAYS (`sync_gateways`): the `proxies.gateways` config entries - one
  `proxy` row with `kind='gateway'` each (a rotating exit per connection;
  never quarantined for a single IP ban - that is the feedback rule's
  business, M10.2.3).
- PUBLIC LISTS (`parse_public_list` + `sync_public_proxies`): plain-text
  `host:port` pages (ProxyScrape format); parsed here, FETCHED by the
  daily job (M10.2.5) - no test or loader touches the network (A7).
  Capped at `max_pool`, `kind='public'`.

SECRETS (rule A3, section 6): credentials NEVER enter the database or a
repr/log line. The DB keeps only `url_hash` (sha256 of the normalized
URL) and the masked `display` (scheme, host and port; the password is
`***`). The raw URL lives ONLY in the in-memory registry
(`get_raw_url(url_hash)`), which M10.2.2's health checks and M10.2.3's
selection use to actually connect.
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from buyerintel.db.models import Proxy
from buyerintel.timeutil import utcnow

log = logging.getLogger(__name__)

ALLOWED_SCHEMES = {"http", "https", "socks5"}

# the in-memory credential registry: url_hash -> raw URL (never logged,
# never persisted; the process restart re-reads it from config/proxies.txt)
_RAW_URLS: dict[str, str] = {}


def get_raw_url(url_hash: str) -> str | None:
    """The raw URL (with credentials) for a proxy id - memory only."""
    return _RAW_URLS.get(url_hash)


@dataclass
class ProxyEntry:
    """One parsed proxy. The repr carries only the hash + masked display -
    `raw_url` (with credentials) exists in memory but never in a repr,
    a log line or the database."""

    raw_url: str = ""
    url_hash: str = ""
    display: str = ""
    scheme: str = ""
    host: str = ""
    port: int = 0
    username: str | None = None
    password: str | None = None     # in memory only
    country: str | None = None
    tags: dict = field(default_factory=dict)
    kind: str = "unknown"
    source: str = "file"

    def __repr__(self) -> str:
        return (f"ProxyEntry(url_hash={self.url_hash!r}, "
                f"display={self.display!r}, kind={self.kind!r}, "
                f"source={self.source!r})")

    __str__ = __repr__


def normalize_proxy_url(url: str) -> str:
    """Lowercase scheme and host, trim whitespace; credentials keep their
    case (they authenticate). No other rewriting - the hash must be
    stable, not clever."""
    url = (url or "").strip()
    parts = urlsplit(url)
    if not parts.scheme or not parts.hostname:
        return url.lower()
    if "@" in parts.netloc:
        userinfo, _, _ = parts.netloc.rpartition("@")
        # lowercase only the host:port part; the userinfo authenticates
        hostport = parts.netloc[len(userinfo) + 1:].lower()
        netloc = f"{userinfo}@{hostport}"
    else:
        netloc = parts.netloc.lower()
    return f"{parts.scheme.lower()}://{netloc}{parts.path}"


def mask_display(scheme: str, username: str | None, host: str,
                 port: int) -> str:
    """The masked display: scheme, host and port - the password is `***`
    (section 6: 'scheme, host and port only, credentials masked')."""
    if username:
        return f"{scheme}://{username}:***@{host}:{port}"
    return f"{scheme}://{host}:{port}"


def parse_proxy_line(line: str) -> ProxyEntry | None:
    """Parse one proxies.txt line (section 5's format). None for blanks,
    comments and lines that are not a valid proxy URL."""
    line = (line or "").strip()
    if not line or line.startswith("#"):
        return None
    tokens = line.split()
    url = tokens[0]
    tags: dict[str, str] = {}
    for token in tokens[1:]:
        if token.startswith("#"):
            break                        # an inline comment ends the line
        key, _, value = token.partition("=")
        if value:
            tags[key] = value
    normalized = normalize_proxy_url(url)
    parts = urlsplit(normalized)
    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_SCHEMES or not parts.hostname:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    if not port:
        return None
    username = parts.username
    password = parts.password
    entry = ProxyEntry(
        raw_url=normalized,
        url_hash=hashlib.sha256(normalized.encode("utf-8")).hexdigest(),
        display=mask_display(scheme, username, parts.hostname.lower(), port),
        scheme=scheme, host=parts.hostname.lower(), port=port,
        username=username, password=password,
        country=tags.get("country"),
        tags=tags, kind=tags.get("kind", "unknown"), source="file")
    _RAW_URLS[entry.url_hash] = entry.raw_url
    return entry


def read_proxy_file(path) -> list[ProxyEntry | None]:
    """Read a proxies.txt file (section 5's format) and parse each line -
    a LOCAL file read only, no network. A missing file is a WARNING
    returning [] (the daily refresh must survive an absent file); the
    caller decides whether an absent file is fatal (the CLI does)."""
    from pathlib import Path

    p = Path(path)
    if not p.is_file():
        log.warning("proxy file %s does not exist - skipped", p)
        return []
    return [parse_proxy_line(line) for line in
            p.read_text(encoding="utf-8", errors="replace").splitlines()]


def _upsert_entry(session: Session, entry: ProxyEntry, *,
                  now=None) -> bool:
    """Insert the entry when its url_hash is new; True when added."""
    now = now if now is not None else utcnow()
    existing = session.scalar(
        select(Proxy).where(Proxy.url_hash == entry.url_hash))
    if existing is not None:
        return False
    session.add(Proxy(
        url_hash=entry.url_hash, display=entry.display, scheme=entry.scheme,
        kind=entry.kind, country=entry.country, tags=entry.tags or None,
        source=entry.source, status="active", added_at=now))
    _RAW_URLS[entry.url_hash] = entry.raw_url
    return True


def sync_file_proxies(session: Session, entries: list[ProxyEntry | None], *,
                      now=None) -> dict:
    """Upsert the file's entries by url_hash; file-sourced rows that are
    NOT in the given entries become `dead` (section 7.1); a dead row that
    returns to the file is revived to `active`. Public and gateway rows
    are not this function's business. Commits."""
    now = now if now is not None else utcnow()
    valid = [e for e in entries if e is not None]
    added = 0
    for entry in valid:
        added += 1 if _upsert_entry(session, entry, now=now) else 0
    current = {e.url_hash for e in valid}
    dead = 0
    for row in session.scalars(select(Proxy).where(Proxy.source == "file")):
        if row.url_hash not in current and row.status != "dead":
            row.status = "dead"
            dead += 1
        elif row.url_hash in current and row.status == "dead":
            row.status = "active"            # back in the file: revived
    session.commit()
    log.debug("proxy file sync: %d entries, %d added, %d dead",
              len(valid), added, dead)
    return {"added": added, "dead": dead, "total": len(valid)}


def sync_gateways(session: Session, gateways: list[dict], *,
                  now=None) -> dict:
    """One `proxy` row per `proxies.gateways` entry (section 7.1):
    `kind='gateway'`, `source='gateway'`; the raw URL in memory only.
    Commits."""
    now = now if now is not None else utcnow()
    added = 0
    for gw in gateways or []:
        url = (gw or {}).get("url") or ""
        entry = parse_proxy_line(url)
        if entry is None:
            log.warning("gateway entry %r is not a valid proxy URL - skipped",
                        (gw or {}).get("name"))
            continue
        entry.kind = "gateway"
        entry.source = "gateway"
        if (gw or {}).get("country") and gw["country"] != "ANY":
            entry.country = gw["country"]
        added += 1 if _upsert_entry(session, entry, now=now) else 0
    session.commit()
    return {"added": added}


def parse_public_list(text: str) -> list[ProxyEntry]:
    """Parse a public proxy list page: plain `host:port` lines (the
    ProxyScrape text format). Junk lines are skipped. Entries get
    `scheme='http'` (the list's protocol), `kind='public'`,
    `source='public'`. No network here - the daily job fetches the text
    (M10.2.5)."""
    entries: list[ProxyEntry] = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "://" in line:
            continue
        host, _, port_text = line.partition(":")
        if not host or not port_text.isdigit():
            continue
        entry = parse_proxy_line(f"http://{host}:{int(port_text)}")
        if entry is not None:
            entry.kind = "public"
            entry.source = "public"
            entry.tags = {}
            entries.append(entry)
    return entries


def sync_public_proxies(session: Session, entries: list[ProxyEntry], *,
                        max_pool: int = 200, now=None) -> dict:
    """Upsert the parsed public entries, capped at `max_pool` (section
    7.1: 'validated, capped at max_pool'). Idempotent. Commits."""
    now = now if now is not None else utcnow()
    added = 0
    for entry in entries[:max_pool]:
        added += 1 if _upsert_entry(session, entry, now=now) else 0
    session.commit()
    return {"added": added, "total": len(entries)}
