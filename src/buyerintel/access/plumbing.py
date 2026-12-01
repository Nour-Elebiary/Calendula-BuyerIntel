"""access/plumbing.py - per-rung proxy argument assembly (05_M10 section
7.5, task M10.2.4).

Each function turns the RAW proxy URL (the memory-registry form, with
credentials) into the argument form the target library accepts - every
form confirmed by `inspect` on the installed versions and, for
FlareSolverr, by the README opened 2026-12-02:

- rung 1 httpx: `httpx.get(url, proxy=<url>, ...)` - httpx 0.28.1 takes
  the credentials inside the URL string.
- rung 2 scrapling `Fetcher.get`: the GetRequestParams TypedDict types
  `proxy: str | None` and `proxy_auth: tuple[str, str] | None` - the
  credentials are SPLIT out of the URL into the tuple.
- rung 3 scrapling `StealthyFetcher.fetch`: the StealthSession TypedDict
  types `proxy: str | dict | tuple` - the dict form is
  `{server, username, password}` (the browser-driver form; the server
  key never carries credentials).
- rung 5 FlareSolverr `request.get`: `"proxy": {"url": scheme://host:
  port}` - the README (opened 2026-12-02) says request.get does NOT
  support username/password (only sessions.create does), so a
  credential-bearing proxy is REFUSED and the note says so (7.5: 'the
  rung uses only proxies without credentials and says so in the attempt
  note').

scrapling's `ProxyRotator` exists but is deliberately NOT used here -
selection, health, cooling and stickiness are ours (7.5's last bullet;
access/selection.py).

Nothing in this module logs the raw URL or its credentials (rule A3).
"""
from __future__ import annotations

from urllib.parse import urlsplit

FLARESOLVERR_CREDENTIAL_NOTE = (
    "flaresolverr request.get does not support proxy credentials "
    "(README opened 2026-12-02) - the credential-bearing proxy was not used")


def _split(raw_url: str) -> tuple:
    """(scheme, host:port, username, password) of a raw proxy URL."""
    parts = urlsplit(raw_url)
    host_port = parts.hostname or ""
    if parts.port:
        host_port = f"{host_port}:{parts.port}"
    return (parts.scheme.lower(), host_port,
            parts.username, parts.password)


def httpx_kwargs(raw_url: str) -> dict:
    """Rung 1's proxy argument: httpx takes the credentials inside the
    URL string (0.28.1)."""
    return {"proxy": raw_url}


def scrapling_fetcher_kwargs(raw_url: str) -> dict:
    """Rung 2's proxy arguments for `Fetcher.get`: `proxy` is a str and
    `proxy_auth` a tuple - the credentials are split out of the URL."""
    scheme, host_port, user, password = _split(raw_url)
    base = f"{scheme}://{host_port}"
    if user is None:
        return {"proxy": base}
    return {"proxy": base, "proxy_auth": (user, password or "")}


def stealthy_fetcher_kwargs(raw_url: str) -> dict:
    """Rung 3's proxy argument for `StealthyFetcher.fetch`: the dict form
    `{server, username, password}` (the browser-driver form)."""
    scheme, host_port, user, password = _split(raw_url)
    proxy: dict = {"server": f"{scheme}://{host_port}"}
    if user is not None:
        proxy["username"] = user
        proxy["password"] = password or ""
    return {"proxy": proxy}


def flaresolverr_proxy_object(raw_url: str) -> tuple[dict | None, str]:
    """Rung 5: the `proxy` object of FlareSolverr's `request.get` -
    `{'url': scheme://host:port}`, the scheme mandatory. A proxy WITH
    credentials is refused: the README opened 2026-12-02 documents that
    request.get does not support username/password. Returns
    (proxy_object_or_None, note) - the note is meant for the attempt
    record."""
    scheme, host_port, user, _password = _split(raw_url)
    if user is not None:
        return None, FLARESOLVERR_CREDENTIAL_NOTE
    return {"url": f"{scheme}://{host_port}"}, ""
