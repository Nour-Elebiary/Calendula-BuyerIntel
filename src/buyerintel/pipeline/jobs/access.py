"""Access-layer pipeline jobs (05_M10 section 13.2, task M10.2.5):
`PROXY_HEALTH` (the check sweep) and `PROXY_REFRESH` (the daily source
refresh). Registered on import via `pipeline.registry.register`.

PROXY_HEALTH runs proxy_health.check_all over the whole pool with the
config's health.check_url / timeout_s / tls_check. PROXY_REFRESH is
section 7.1's daily maintenance: re-read every proxies.files entry,
sync the gateways, and (when public_sources.enabled) FETCH the public
list URLs, validate and cap them at max_pool - the only network call in
this module, made by the worker at runtime (tests monkeypatch it; A7).

Commit note: the handlers call the sync/check functions which commit -
these are monitoring/maintenance writes over the proxy tables, safe to
land incrementally (a mid-sweep failure leaves earlier results recorded
instead of losing the sweep; DECISIONS, M10.2.5).
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from buyerintel.access.config import load_access_config
from buyerintel.pipeline.registry import register

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from buyerintel.db.models import WorkItem
    from buyerintel.pipeline.worker import JobOutcome

# section 5.1: GeoNode's list API needs a browser User-Agent - a generic
# Chrome UA is sent for every public-list fetch
PUBLIC_LIST_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 "
                  "Safari/537.36")


def _fetch_public_text(url: str) -> str:
    """One public-list fetch (plain text). Replaced in tests (A7)."""
    import httpx

    response = httpx.get(url, timeout=30, headers={"User-Agent": PUBLIC_LIST_UA},
                         follow_redirects=True)
    response.raise_for_status()
    return response.text


@register("PROXY_HEALTH")
def proxy_health_job(session: Session, item: WorkItem) -> JobOutcome:
    """The health sweep (section 7.2's 'every health.interval_s'): check
    every proxy through the configured check_url. Result: the
    checked/ok/network/tls_untrusted counts."""
    from buyerintel.access.proxy_health import check_all
    from buyerintel.pipeline.worker import JobOutcome

    health = load_access_config().proxies.health
    stats = check_all(session, check_url=health.check_url,
                      timeout_s=float(health.timeout_s),
                      tls_check=health.tls_check)
    return JobOutcome(result=stats)


@register("PROXY_REFRESH")
def proxy_refresh_job(session: Session, item: WorkItem) -> JobOutcome:
    """The daily refresh (section 7.1): re-read the proxy files, sync the
    gateways, fetch + validate + cap the public lists. Result: the per
    source counts."""
    from buyerintel.access.proxies import (
        parse_public_list,
        read_proxy_file,
        sync_file_proxies,
        sync_gateways,
        sync_public_proxies,
    )
    from buyerintel.pipeline.worker import JobOutcome

    cfg = load_access_config().proxies
    files: dict = {"added": 0}
    for path in cfg.files:
        stats = sync_file_proxies(session, read_proxy_file(path))
        files["added"] += stats.get("added", 0)
    gateways = sync_gateways(session, cfg.gateways)
    public: dict = {"fetched": 0, "added": 0}
    if cfg.public_sources.enabled:
        for url in cfg.public_sources.urls:
            text = _fetch_public_text(url)
            entries = parse_public_list(text)
            stats = sync_public_proxies(session, entries,
                                        max_pool=cfg.public_sources.max_pool)
            public["fetched"] += 1
            public["added"] += stats.get("added", 0)
    return JobOutcome(result={"file_added": files["added"],
                              "gateway_added": gateways.get("added", 0),
                              "public_added": public["added"],
                              "public_fetched": public["fetched"]})


@register("PROXY_SYNC_WEBSHARE")
def proxy_sync_webshare_job(session: Session, item: WorkItem) -> JobOutcome:
    """The daily Webshare sync (17.4, task M10.A.4): fetch the valid
    direct proxies, write data/proxies.webshare.txt (one more loader
    file), sync the proxy table. Without a key: an honest skip (the
    free capacity was never granted). Credentials never in the result
    or a log (A3)."""
    from buyerintel.access.webshare import sync_webshare
    from buyerintel.pipeline.worker import JobOutcome

    out = sync_webshare(session)
    if out.get("skipped"):
        return JobOutcome(result={"skipped": out["skipped"]})
    return JobOutcome(result={"fetched": out["fetched"],
                              "written": out["written"],
                              "added": out["sync"]["added"]})
