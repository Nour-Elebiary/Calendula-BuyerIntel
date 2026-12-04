"""The camoufox backend for rung 3 (the owner's adoption, 2026-12-04).

scrapling's StealthyFetcher (the default rung 3) already rides
patchright - patchright is IN the stack; this adds camoufox (the
patched Firefox, MPL-2.0) as the rung-3 backend option: the ONLY
stealth browser that passes headless detection (measured 2026-09).

The launcher surface is introspected on the installed package
(2026-12-04, capture log): `from camoufox.sync_api import Camoufox` -
a context manager yielding a Playwright Browser/BrowserContext;
launch_options take `proxy` and `headless`; the browser binary
fetches once via `python -m camoufox fetch` (the owner's runtime
step; missing = BlockedError(3, "unavailable: camoufox not
installed"), the rung4 pattern - a technical skip, never a crash).

A7: the tests fake the launcher and the page objects (no browser, no
network).
"""

from __future__ import annotations

import pytest

from buyerintel.enrich.fetch import BlockedError


class _FakeResponse:
    status = 200
    url = "https://acme.example/shop"


class _FakePage:
    def __init__(self, html="<html><body>ok</body></html>"):
        self._html = html
        self.url = "https://acme.example/shop"
        self.calls = []
        self.context = _FakeContext(self)

    def goto(self, url, **kw):
        self.calls.append(("goto", url))
        return _FakeResponse()

    def content(self):
        return self._html

    def close(self):
        self.calls.append(("close",))


class _FakeContext:
    def __init__(self, page):
        self._page = page

    def new_page(self):
        return self._page

    def cookies(self):
        return [{"name": "cf_clearance", "value": "x",
                 "domain": "acme.example", "path": "/"}]


class _FakeCamoufox:
    """The launcher context-manager stand-in."""

    def __init__(self, record, **launch_options):
        self.record = record
        self.record["launch_options"] = launch_options

    def __enter__(self):
        page = _FakePage()
        self.record["page"] = page
        self.record["browser"] = _FakeContext(page)
        return self.record["browser"]

    def __exit__(self, *a):
        return False


def _backend(monkeypatch, record, *, page_action=None):
    import buyerintel.access.camoufox_backend as mod

    monkeypatch.setattr(mod, "_import_camoufox",
                        lambda: type("M", (), {"Camoufox":
                                               lambda *a, **kw:
                                               _FakeCamoufox(record,
                                                             **kw)})())
    return mod.fetch_via_camoufox


def test_fetch_returns_the_page_shape(monkeypatch):
    record = {}
    fetch = _backend(monkeypatch, record)
    out = fetch("https://acme.example/shop", transport=None)
    assert out["status"] == 200
    assert "ok" in out["html"]
    assert out["cookies"][0]["name"] == "cf_clearance"
    assert out["final_url"] == "https://acme.example/shop"


def test_proxy_flows_into_the_launch_options(monkeypatch):
    record = {}
    fetch = _backend(monkeypatch, record)
    fetch("https://acme.example/shop",
          proxy_url="socks5://127.0.0.1:9050")
    assert record["launch_options"]["proxy"] == {
        "server": "socks5://127.0.0.1:9050"}


def test_no_proxy_launches_clean(monkeypatch):
    record = {}
    fetch = _backend(monkeypatch, record)
    fetch("https://acme.example/shop")
    assert "proxy" not in record["launch_options"]


def test_rung3_camoufox_branch_returns_a_rung_response(monkeypatch):
    """build_rungs with rung3_backend=camoufox routes rung 3 through
    the camoufox backend - the SAME rung dict key (3), the names
    unchanged."""
    import buyerintel.access.rungs as rungs_mod

    record = {}
    fetch = _backend(monkeypatch, record)

    monkeypatch.setattr(rungs_mod, "_camoufox_fetch",
                        lambda url, **kw: fetch(url, **kw))

    rungs = rungs_mod.build_rungs(
        ladder={"rung3_scrapling_dynamic": True,
                "rung3_backend": "camoufox"},
        transports={})
    assert 3 in rungs


def test_rung3_defaults_to_scrapling(monkeypatch):
    import buyerintel.access.rungs as rungs_mod

    # no rung3_backend key -> scrapling (the names/behaviour unchanged)
    rungs = rungs_mod.build_rungs(
        ladder={"rung3_scrapling_dynamic": True}, transports={})
    assert 3 in rungs


def test_missing_package_is_a_technical_skip(monkeypatch):
    import buyerintel.access.camoufox_backend as mod

    def boom():
        raise ModuleNotFoundError("No module named 'camoufox'")

    monkeypatch.setattr(mod, "_import_camoufox", boom)
    with pytest.raises(BlockedError) as exc:
        mod.require_camoufox()
    assert "camoufox not installed" in str(exc.value)
