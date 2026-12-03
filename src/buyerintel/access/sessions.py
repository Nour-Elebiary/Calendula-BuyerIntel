"""access/sessions.py - the session store (05_M10 section 8.4, task
M10.3.3).

For the HTTP rungs, cookies are stored in `session_state` per
(host, profile, proxy) with the user agent that EARNED them and an
expiry (the cookie's own expiry, otherwise one hour). After a solved
challenge (a Cloudflare clearance cookie, a Google consent cookie, a
solver token exchange that sets cookies) the caller stores the
resulting cookies immediately; a stored cookie set is reused ONLY when
the profile's user agent and the proxy match the ones stored, because
clearance cookies are bound to both.

Rule A2 is enforced by construction: the ONLY writer of session_state
is the fetch path (the fetch/solve results) - nothing in this module
can reach the owner's own browser, and only PUBLIC-site session cookies
(consent, clearance) ever belong here.

The row's expires_at is the EARLIEST of the cookies' own expiries (a
cookie without a usable expiry - including Playwright's expires <= 0
session cookies - gets the one-hour default): reuse stops when ANY
cookie is stale, the conservative reading. An expired set is deleted,
not served. The browser rung's user_data_dir (data/profiles/<profile
id>) is a real, lazily-created directory - it persists across reloads
by being a file.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from buyerintel.config import PROJECT_ROOT
from buyerintel.db.models import SessionState
from buyerintel.timeutil import utcnow

log = logging.getLogger(__name__)

DEFAULT_TTL = timedelta(hours=1)      # 8.4: 'otherwise one hour'


def _cookie_expiry(cookie: dict, *, now: datetime) -> datetime:
    """One cookie's own expiry, or the one-hour default. Playwright's
    session cookies carry expires = -1 (or 0) - the default. A numeric
    string is accepted; anything else falls back to the default."""
    default = now + DEFAULT_TTL
    raw = cookie.get("expires")
    if isinstance(raw, str):
        try:
            raw = float(raw)
        except ValueError:
            return default
    if not isinstance(raw, (int, float)) or raw <= 0:
        return default
    # cookie expiries are second-granular - truncate to the second
    expires = datetime.fromtimestamp(int(raw), tz=UTC).replace(
        tzinfo=None)
    return max(expires, now) if expires > now else default


def store_cookies(session: Session, *, host: str, profile_id: int,
                  proxy_id: int, user_agent: str, cookies: list[dict],
                  now: datetime | None = None) -> SessionState:
    """Upsert the cookie set for (host, profile, proxy) - the UNIQUE
    key's row is REPLACED (the new set + the new earning user agent);
    it never duplicates. Only cookies with a name are kept; garbage
    expiries fall back to the one-hour default. Commits."""
    now = now if now is not None else utcnow()
    kept = [c for c in (cookies or []) if c.get("name")]
    expires_at = min((_cookie_expiry(c, now=now) for c in kept),
                     default=now + DEFAULT_TTL)
    row = session.query(SessionState).filter_by(
        host=host, profile_id=profile_id, proxy_id=proxy_id).one_or_none()
    if row is None:
        row = SessionState(host=host, profile_id=profile_id,
                           proxy_id=proxy_id)
        session.add(row)
    row.cookies = kept
    row.user_agent = user_agent
    row.updated_at = now
    row.expires_at = expires_at
    session.commit()
    log.info("session_state stored host=%s profile=%s proxy=%s cookies=%d "
             "expires_at=%s", host, profile_id, proxy_id, len(kept),
             expires_at)
    return row


def load_cookies(session: Session, *, host: str, profile_id: int,
                 proxy_id: int, user_agent: str,
                 now: datetime | None = None) -> list[dict] | None:
    """The stored cookie set - ONLY when the profile's user agent AND
    the proxy match the ones stored (8.4: clearance cookies are bound to
    both) and the set is not expired. An expired set is DELETED (never
    served). None otherwise."""
    now = now if now is not None else utcnow()
    row = session.query(SessionState).filter_by(
        host=host, profile_id=profile_id, proxy_id=proxy_id).one_or_none()
    if row is None:
        return None
    if (row.expires_at is not None and row.expires_at <= now):
        session.delete(row)
        session.commit()
        log.info("session_state expired host=%s profile=%s proxy=%s - "
                 "deleted", host, profile_id, proxy_id)
        return None
    if row.user_agent != user_agent:
        return None
    return list(row.cookies or [])


def cookies_as_dict(cookies: list[dict] | None) -> dict[str, str]:
    """The rung-2 shape (dict[str, str]) from the stored list -
    name -> value; entries without a name are skipped (M10.3.2 left the
    conversion to the session store)."""
    return {c["name"]: c["value"] for c in (cookies or []) if c.get("name")}


def ensure_user_data_dir(profile_id, *, persist_dir: str = "data/profiles",
                         base: Path | None = None) -> Path:
    """8.4: the browser rung's user_data_dir = data/profiles/<profile
    id>, created lazily (parents included, idempotent). The directory
    persists across reloads by being a real directory."""
    root = Path(base) if base is not None else PROJECT_ROOT
    path = root / persist_dir / str(profile_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def prune_sessions(session: Session, *, now: datetime | None = None) -> int:
    """Delete the EXPIRED session_state rows (expires_at in the past;
    rows without an expiry are kept - 13.2's access_prune). Returns the
    deleted count. Idempotent. Commits."""
    from sqlalchemy import delete

    now = now if now is not None else utcnow().replace(tzinfo=None)
    result = session.execute(
        delete(SessionState).where(
            SessionState.expires_at.is_not(None),
            SessionState.expires_at < now))
    session.commit()
    return result.rowcount or 0
