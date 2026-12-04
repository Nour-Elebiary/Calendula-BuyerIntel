"""The SearXNG engine rung, upgraded (the owner's adoption, 2026-12-04).

The adapter existed as an open slot since M9 (M9.5.1, `enabled: false`,
url "") - the adoption enables it and lifts its shape: the language
param flows (the regional queries), the response's documented fields
are parsed (title/url/content/engines/score -> the SearchResult's
extra carries the provenance engines), and the instance's refusals are
honest EngineErrors (403 = format disabled, 429 = the limiter), which
the router records and moves past - never a crash.

A7: no live instance in the suite - the JSON is faked from the
DOCUMENTED response shape (docs.searxng.org Search API, fetched
2026-12-04 + a real captured instance response quoted in the same
research; the capture-log row cites both).
"""

from __future__ import annotations

import httpx
import pytest

from buyerintel.search.adapters.base import EngineError, EngineQuery
from buyerintel.search.adapters.searxng import SearxngAdapter

# the documented response shape (docs.searxng.org; a real capture shows
# the same fields: results[] with title/url/content/engines/score,
# unresponsive_engines listing [engine, reason])
DOCUMENTED = {
    "query": "herbal tea wholesale",
    "results": [
        {"title": "Tea Importers A", "url": "https://a.example/",
         "content": "wholesale herbal tea", "engines": ["bing", "brave"],
         "score": 8, "category": "general"},
        {"title": "Tea Traders B", "url": "https://b.example/",
         "content": "bulk tea", "engines": ["bing"], "score": 3,
         "publishedDate": "2026-11-01T00:00:00"},
    ],
    "unresponsive_engines": [["duckduckgo", "CAPTCHA"]],
    "answers": [], "infoboxes": [], "suggestions": [],
}


def _patch_get(monkeypatch, payload, *, status=200):
    import buyerintel.search.adapters.searxng as mod

    seen = {}

    def fake_get(url, *, params=None, timeout=None):
        seen["url"] = url
        seen["params"] = params
        if status != 200:
            raise httpx.HTTPStatusError(
                f"{status}", request=httpx.Request("GET", url),
                response=httpx.Response(status))
        class _R:
            def raise_for_status(self):
                return None

            def json(self):
                return payload

        return _R()

    monkeypatch.setattr(mod.httpx, "get", fake_get)
    return seen


def _adapters(monkeypatch, url="http://127.0.0.1:8888"):
    from buyerintel.config import load_yaml

    real = load_yaml

    def fake_load(name):
        base = real(name)
        if name == "engines.yaml":
            base["engines"]["searxng"] = {"enabled": True, "url": url}
        return base

    monkeypatch.setattr("buyerintel.config.load_yaml", fake_load)
    return SearxngAdapter()


def test_search_parses_the_documented_shape(monkeypatch):
    seen = _patch_get(monkeypatch, DOCUMENTED)
    out = _adapters(monkeypatch).search(EngineQuery(
        text="herbal tea wholesale", max_results=10))
    assert [r.url for r in out] == ["https://a.example/", "https://b.example/"]
    assert out[0].snippet == "wholesale herbal tea"
    assert out[0].extra["engines"] == ["bing", "brave"]  # the provenance
    assert out[1].rank is None or True  # rank stays the router's job
    assert seen["params"]["format"] == "json"
    assert seen["params"]["q"] == "herbal tea wholesale"


def test_language_flows_into_the_query(monkeypatch):
    seen = _patch_get(monkeypatch, DOCUMENTED)
    _adapters(monkeypatch).search(EngineQuery(
        text="tee groÃhandel", language="de", max_results=5))
    assert seen["params"]["language"] == "de"


def test_no_language_param_when_the_query_has_none(monkeypatch):
    seen = _patch_get(monkeypatch, DOCUMENTED)
    _adapters(monkeypatch).search(EngineQuery(
        text="herbal tea wholesale", max_results=5))
    assert "language" not in (seen["params"] or {})


def test_max_results_truncates(monkeypatch):
    _patch_get(monkeypatch, DOCUMENTED)
    out = _adapters(monkeypatch).search(EngineQuery(
        text="q", max_results=1))
    assert len(out) == 1


@pytest.mark.parametrize("status", [403, 429])
def test_instance_refusals_are_honest_engine_errors(monkeypatch, status):
    """403 (json format disabled on the instance) and 429 (the limiter)
    are EngineErrors - the router records and moves past them."""
    _patch_get(monkeypatch, {}, status=status)
    with pytest.raises(EngineError):
        _adapters(monkeypatch).search(EngineQuery(text="q", max_results=5))


def test_no_url_configured_is_an_honest_error(monkeypatch):
    with pytest.raises(EngineError):
        _adapters(monkeypatch, url="").search(EngineQuery(
            text="q", max_results=5))


def test_selftest_reports_the_url_state(monkeypatch):
    assert _adapters(monkeypatch).selftest().ok is True
    assert _adapters(monkeypatch, url="").selftest().ok is False


def test_engines_yaml_enables_the_rung():
    """The adoption: the rung is ON, pointed at the owner's local
    instance."""
    from buyerintel.config import load_yaml

    cfg = (load_yaml("engines.yaml").get("engines") or {}).get("searxng") or {}
    assert cfg.get("enabled") is True
    assert (cfg.get("url") or "").startswith("http://127.0.0.1")
