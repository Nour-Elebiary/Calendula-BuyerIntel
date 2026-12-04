"""The Tor egress fallback (the owner's override, 2026-12-04).

Tor is a CLIENT - the standard Tor service's SocksPort on localhost
joins the proxy pool as a targeted fallback exit when the Webshare
pool fails for a host (blocks, geo-block, quota). We are never a
relay/exit node (the 2026-11-14 boundary, unchanged).

A7: no network - the reachability check is a plain TCP connect against
a LOCAL listener; the sync is offline (upsert/remove the Proxy row);
the transports take the socks5:// URL from the pool like any proxy
(curl_cffi natively; httpx via the socks extra - checked).
"""

from __future__ import annotations

import socket

from sqlalchemy import select

from buyerintel.db.models import Proxy


def _open_local_port():
    """A real listening TCP port on the loopback (the Tor SocksPort's
    stand-in for the reachability check)."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    return srv, port


def test_tor_reachable_true_on_an_open_port_and_false_on_a_closed_one():
    from buyerintel.access.tor import tor_reachable

    srv, port = _open_local_port()
    try:
        assert tor_reachable("127.0.0.1", port) is True
    finally:
        srv.close()
    # a port with nothing listening -> not reachable (the owner has no
    # Tor service running)
    assert tor_reachable("127.0.0.1", 1) is False


def test_sync_tor_proxy_upserts_an_active_row_when_reachable(session):
    from buyerintel.access.tor import sync_tor_proxy

    srv, port = _open_local_port()
    try:
        out = sync_tor_proxy(session, {"control_host": "127.0.0.1",
                                       "socks_port": port, "enabled": True})
    finally:
        srv.close()
    assert out["status"] == "active"
    row = session.scalars(select(Proxy).where(
        Proxy.source == "tor")).one()
    assert row.kind == "tor"
    assert row.scheme == "socks5"
    assert "socks5://127.0.0.1:" in (row.display or "")
    # no credentials anywhere (A3): the display carries scheme/host/port
    assert "@" not in (row.display or "")


def test_sync_tor_proxy_marks_the_row_dead_when_the_service_is_down(session):
    from buyerintel.access.tor import sync_tor_proxy

    out = sync_tor_proxy(session, {"control_host": "127.0.0.1",
                                   "socks_port": 1, "enabled": True})
    assert out["status"] == "dead"
    row = session.scalars(select(Proxy).where(
        Proxy.source == "tor")).one()
    assert row.status == "dead"      # honest: the exit is not usable


def test_sync_tor_proxy_is_idempotent_and_flips_status_with_the_service(session):
    from buyerintel.access.tor import sync_tor_proxy

    cfg = {"control_host": "127.0.0.1", "socks_port": 1, "enabled": True}
    sync_tor_proxy(session, cfg)
    sync_tor_proxy(session, cfg)
    assert session.scalars(select(Proxy).where(
        Proxy.source == "tor")).all().__len__() == 1

    srv, port = _open_local_port()
    try:
        out = sync_tor_proxy(session, {**cfg, "socks_port": port})
    finally:
        srv.close()
    assert out["status"] == "active"
    rows = session.scalars(select(Proxy).where(Proxy.source == "tor")).all()
    assert len(rows) == 1                # the same row, revived
    assert rows[0].status == "active"


def test_sync_tor_proxy_removes_the_row_when_disabled(session):
    from buyerintel.access.tor import sync_tor_proxy

    srv, port = _open_local_port()
    try:
        sync_tor_proxy(session, {"control_host": "127.0.0.1",
                                 "socks_port": port, "enabled": True})
    finally:
        srv.close()
    assert session.scalars(select(Proxy).where(
        Proxy.source == "tor")).one() is not None
    out = sync_tor_proxy(session, {"enabled": False})
    assert out["status"] == "disabled"
    assert session.scalars(select(Proxy).where(
        Proxy.source == "tor")).all() == []


def test_the_refresh_job_syncs_the_tor_exit(session, monkeypatch):
    """PROXY_REFRESH keeps the pool's Tor exit in step (the owner's
    override: Tor when Webshare falls)."""
    from buyerintel.access import tor as tor_mod
    from buyerintel.pipeline.registry import REGISTRY

    srv, port = _open_local_port()
    monkeypatch.setattr(tor_mod, "load_tor_cfg",
                        lambda cfg=None: {"control_host": "127.0.0.1",
                                          "socks_port": port,
                                          "enabled": True})
    REGISTRY["PROXY_REFRESH"](session, type("I", (), {"payload": {}})())
    row = session.scalars(select(Proxy).where(Proxy.source == "tor")).one()
    assert row.status == "active"
    srv.close()


def test_tor_socks_url_is_a_valid_pool_entry_for_the_transports():
    """The tor row's URL flows through the plumbing's rung arguments
    like any proxy (a socks5 URL: httpx takes proxy=<url> with the
    socks extra; curl_cffi natively; scrapling's proxy arg a str)."""
    from buyerintel.access.plumbing import httpx_kwargs

    kwargs = httpx_kwargs("socks5://127.0.0.1:9050")
    assert kwargs == {"proxy": "socks5://127.0.0.1:9050"}
