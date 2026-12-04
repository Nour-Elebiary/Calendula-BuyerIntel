"""access/tor.py - the Tor egress fallback (the owner's override,
2026-12-04; DECISIONS).

The boundary from 2026-11-14 is UNCHANGED: we run a Tor CLIENT only,
never a relay or exit node (running one carries other people's
anonymous traffic through the owner's connection - real legal
exposure). The owner's override changes WHEN Tor is used, not THAT we
are only a client: the standard Tor service's SocksPort on the
loopback joins the proxy pool as a targeted fallback exit - when the
Webshare pool's rows cool down or die for a host (blocks, geo-block,
quota), the healthy tor row is the exit the rotation falls to.

How it stays "fallback, not default": the row's health (success_ema /
latency) and the selector's weights decide; a Webshare row that works
outranks a tor row on latency, and tor is just another exit - but it
never cools down for third-party reasons (no vendor quota), so it is
the pool's stable last resort.

sync_tor_proxy upserts ONE kind='tor' Proxy row: active while the
SocksPort answers a TCP connect, dead when the service is down
(honest), removed when disabled. PROXY_REFRESH calls it on every
daily sweep. The transports take the row's socks5:// URL through the
same plumbing as any proxy (curl_cffi natively; httpx needs the socks
extra - httpx[socks] is in the dependencies).

Nothing here ever logs a proxy URL - ids and the masked display only
(rule A3); the tor URL carries no credentials by construction.
"""

from __future__ import annotations

import hashlib
import logging
import socket

from sqlalchemy import select
from sqlalchemy.orm import Session

from buyerintel.db.models import Proxy

log = logging.getLogger(__name__)

# the Proxy.source column is String(10)
SOURCE = "tor"


def load_tor_cfg(config: dict | None = None) -> dict:
    """network.yaml's `tor` block (or the passed override in tests)."""
    if config is not None:
        return config
    from buyerintel.config import load_yaml

    return (load_yaml("network.yaml") or {}).get("tor") or {}


def tor_reachable(host: str, port: int, *, timeout_s: float = 3.0) -> bool:
    """A plain TCP connect against the SocksPort - the liveness signal
    for the pool row (the SOCKS handshake is the transports' job)."""
    try:
        with socket.create_connection((host, int(port)),
                                      timeout=timeout_s):
            return True
    except OSError:
        return False


def _upsert(session: Session, url_hash: str, display: str,
            status: str) -> Proxy:
    row = session.scalars(select(Proxy).where(
        Proxy.source == SOURCE)).first()
    if row is None:
        row = Proxy(url_hash=url_hash, source=SOURCE)
        session.add(row)
    row.url_hash = url_hash
    row.display = display
    row.scheme = "socks5"
    row.kind = "tor"
    row.status = status
    if status == "active" and row.success_ema is None:
        row.success_ema = 0.5          # the neutral prior (7.4)
    session.flush()
    return row


def sync_tor_proxy(session: Session, config: dict | None = None,
                   *, now=None) -> dict:
    """Keep ONE kind='tor' proxy row in step with the Tor service.

    enabled=False removes the row (the owner turned the fallback off);
    the SocksPort reachable -> active; not reachable -> dead (honest:
    the exit is not usable, the selector skips dead rows). Returns
    {'status': active|dead|disabled}. Never logs the URL (A3)."""
    cfg = load_tor_cfg(config)
    if not cfg.get("enabled", False):
        row = session.scalars(select(Proxy).where(
            Proxy.source == SOURCE)).first()
        if row is not None:
            session.delete(row)
            session.flush()
        return {"status": "disabled"}

    host = str(cfg.get("control_host") or "127.0.0.1")
    port = int(cfg.get("socks_port") or 9050)
    raw = f"socks5://{host}:{port}"
    url_hash = hashlib.sha256(raw.encode()).hexdigest()
    display = f"socks5://{host}:{port} (tor)"
    if tor_reachable(host, port):
        row = _upsert(session, url_hash, display, "active")
        session.commit()
        log.info("tor fallback ACTIVE (proxy id %s)", row.id)
        return {"status": "active", "proxy_id": row.id}
    row = _upsert(session, url_hash, display, "dead")
    session.commit()
    log.info("tor fallback DOWN (proxy id %s) - the SocksPort is not "
             "answering", row.id)
    return {"status": "dead", "proxy_id": row.id}
