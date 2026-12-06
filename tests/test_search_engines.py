"""Engine adapters from live-captured fixtures (04_M9 s8.2, task M9.5.4).

Captured 2026-11-28 by the light HTTP method (scrapling Fetcher.get /
browser-impersonating request, one polite attempt per engine):
- bing, naver, yahoo_japan: REAL result pages -> parsers written from the
  fixtures, adapters ENABLED.
- google (no API keys; HTML is a JS shell/captcha), brave (429, then a
  challenge, then a JS-only page), baidu (seccaptcha, EN and ZH queries),
  yandex (showcaptcha): NO fixture -> adapters registered disabled and
  selftests report `unverified` - per s8.2 and R3 (parsers only from
  saved fixtures).
"""

from __future__ import annotations

import base64
from pathlib import Path

import pytest

import buyerintel.search.adapters.light as light_mod
from buyerintel.search.adapters import (
    ADAPTER_CLASSES,
    BaiduAdapter,
    BingAdapter,
    BraveAdapter,
    EngineError,
    EngineQuery,
    GoogleCSEAdapter,
    NaverAdapter,
    YahooJapanAdapter,
    YandexAdapter,
)
from buyerintel.search.adapters.base import SelftestResult

FIXTURES = Path(__file__).parent / "fixtures" / "search"


def _fixture(name: str) -> str:
    return (FIXTURES / f"{name}.html").read_text(encoding="utf-8", errors="replace")


def _no_network(monkeypatch):
    def forbid(*a, **kw):
        raise AssertionError("an unverified adapter must not touch network")

    monkeypatch.setattr(light_mod, "light_get", forbid)


# ------------------------------------------------------------------ bing


def test_bing_parser_from_fixture():
    from buyerintel.search.adapters.bing import parse_results

    results = parse_results(_fixture("bing"))
    assert len(results) >= 10
    assert results[0].title == "Herb - Wikipedia"
    assert results[0].rank == 1
    assert all(r.engine == "bing" for r in results)
    # the /ck/a redirects are resolved to the real target URLs
    assert all(not r.url.startswith("https://www.bing.com/ck/") for r in results)
    assert all(r.url.startswith(("http://", "https://")) for r in results)
    assert any("wikipedia.org" in r.url for r in results)
    ranks = [r.rank for r in results]
    assert ranks == list(range(1, len(results) + 1))


def test_bing_redirect_decode():
    from buyerintel.search.adapters.bing import decode_bing_url

    target = "https://example.org/herbs"
    encoded = "a1" + base64.urlsafe_b64encode(target.encode()).decode().rstrip("=")
    href = "https://www.bing.com/ck/a?!&p=deadbeef&u=" + encoded + "&ntb=1&rpid=123"
    assert decode_bing_url(href) == target
    # a plain URL passes through; a broken u param yields None -> skipped
    assert decode_bing_url("https://example.org/plain") == "https://example.org/plain"
    assert decode_bing_url("https://www.bing.com/ck/a?!&p=x&u=@@@") is None


def test_bing_adapter_search_and_selftest(monkeypatch):
    monkeypatch.setattr(light_mod, "light_get", lambda url, **kw: _fixture("bing"))
    out = BingAdapter().search(EngineQuery(text="herbs importer germany"))
    assert len(out) >= 10 and out[0].engine == "bing"

    result = BingAdapter().selftest()
    assert isinstance(result, SelftestResult)
    assert result.ok is True and result.engine == "bing"

    def blocked(url, **kw):
        raise EngineError("bing", "blocked", captcha=True)

    monkeypatch.setattr(light_mod, "light_get", blocked)
    with pytest.raises(EngineError):
        BingAdapter().search(EngineQuery(text="x"))
    result = BingAdapter().selftest()
    assert result.ok is False and "blocked" in result.detail.lower()


# ----------------------------------------------------------------- naver


def test_naver_parser_from_fixture():
    from buyerintel.search.adapters.naver import parse_results

    results = parse_results(_fixture("naver"))
    assert len(results) >= 10
    assert all(r.engine == "naver" for r in results)
    # only external URLs, no naver-hosted links
    assert all(
        not r.url.partition("/")[2].endswith(("naver.com", "naver.net", "pstatic.net"))
        for r in results
    )
    # the '새 창 열림' (open in new window) marker is stripped from titles
    assert all("새 창 열림" not in r.title for r in results)
    assert any("foodguys.com" in r.url for r in results)


def test_naver_adapter_search_and_selftest(monkeypatch):
    monkeypatch.setattr(light_mod, "light_get", lambda url, **kw: _fixture("naver"))
    out = NaverAdapter().search(EngineQuery(text="herbs importer"))
    assert len(out) >= 10 and out[0].engine == "naver"
    assert NaverAdapter().selftest().ok is True


# ----------------------------------------------------------- yahoo_japan


def test_yahoo_japan_parser_from_fixture():
    from buyerintel.search.adapters.yahoo_japan import parse_results

    results = parse_results(_fixture("yahoo_japan"))
    assert len(results) >= 5
    assert results[0].title == "Egy Herbs"
    assert all(r.engine == "yahoo_japan" for r in results)
    # only external URLs, no yahoo-hosted links
    assert all("yahoo.co.jp" not in r.url and "yahoo.com" not in r.url for r in results)
    assert any(r.title.startswith("Agripure") for r in results)


def test_yahoo_japan_adapter_search_and_selftest(monkeypatch):
    monkeypatch.setattr(light_mod, "light_get", lambda url, **kw: _fixture("yahoo_japan"))
    out = YahooJapanAdapter().search(EngineQuery(text="herbs importer"))
    assert len(out) >= 5 and out[0].engine == "yahoo_japan"
    assert YahooJapanAdapter().selftest().ok is True


# ------------------------------------------- the unverified four (s8.2)


def test_unverified_adapters_do_not_touch_network_and_report_unverified(monkeypatch):
    for adapter in (GoogleCSEAdapter(), BraveAdapter(), YandexAdapter(), BaiduAdapter()):
        _no_network(monkeypatch)
        with pytest.raises(EngineError):
            adapter.search(EngineQuery(text="x"))
        monkeypatch.setattr(light_mod, "light_get", lambda url, **kw: pytest.fail("network"))
        result = adapter.selftest()
        assert result.ok is False
        assert "unverified" in result.detail.lower()


def test_google_html_fallback_unverified_no_parser():
    """R3: no google fixture -> the HTML fallback must not invent a parser."""
    import buyerintel.search.adapters.google as gmod

    monkeypatch_secrets = {"google_cse_api_key": None, "google_cse_id": None}
    orig = gmod.load_secrets
    gmod.load_secrets = lambda: monkeypatch_secrets  # noqa: PLW0603
    try:
        with pytest.raises(EngineError):
            GoogleCSEAdapter().search(EngineQuery(text="x"))
        result = GoogleCSEAdapter().selftest()
        assert result.ok is False
        assert "unverified" in result.detail.lower()
    finally:
        gmod.load_secrets = orig


# -------------------------------------------------------------- registry


def test_registry_holds_the_nine_engines():
    assert set(ADAPTER_CLASSES) == {
        "duckduckgo",
        "google",
        "searxng",
        "bing",
        "brave",
        "yandex",
        "baidu",
        "naver",
        "yahoo_japan",
        "osm",
        "google_maps",
    }
    for engine, adapter in ADAPTER_CLASSES.items():
        assert adapter.name == engine
        assert callable(adapter.search) and callable(adapter.selftest)


def test_enabled_flags_match_fixture_state():
    """s8.2: enabled only if the test used a live-captured fixture."""
    from buyerintel.config import load_yaml

    engines = load_yaml("engines.yaml").get("engines") or {}
    assert engines["bing"]["enabled"] is True
    assert engines["naver"]["enabled"] is True
    assert engines["yahoo_japan"]["enabled"] is True
    assert engines["osm"]["enabled"] is True  # verified (M9.5.5)
    # google_maps: verified (M10.8.5) - the LIVE feed + place fixtures
    # captured by the camoufox rung 2026-12-06 (the parser is written
    # against the real DOM)
    assert engines["google_maps"]["enabled"] is True
    for unverified in ("google", "brave", "yandex", "baidu", "sogou"):
        assert engines[unverified]["enabled"] is False, unverified
    # searxng: the owner's adoption (2026-12-04) - enabled against the
    # owner's LOCAL instance (the documented JSON schema; the first live
    # run of `search-selftest` is the fixture verification)
    assert engines["searxng"]["enabled"] is True
    assert (engines["searxng"]["url"] or "").startswith("http://127.0.0.1")


# ------------------------------------------------------------ the CLI


def test_search_selftest_cli_prints_truthful_status(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from buyerintel.cli import app

    class Ok:
        name = "bing"

        def selftest(self):
            return SelftestResult(engine="bing", ok=True, detail="live query")

    from buyerintel.search.adapters.unverified import UnverifiedAdapter

    class Unverified(UnverifiedAdapter):
        name = "brave"

        def selftest(self):
            return SelftestResult(
                engine="brave", ok=False, detail="unverified: no response fixture"
            )

    # s8.7 (M9.5.6): the full run reports ok / blocked / parse_failed /
    # unverified / disabled; disabled engines with an unverified adapter
    # report `unverified` (static probe, no network), the rest `disabled`.
    fake = {"bing": Ok(), "brave": Unverified()}
    import buyerintel.search.adapters as adapters_pkg

    monkeypatch.setattr(adapters_pkg, "get_adapter", lambda name: fake.get(name))
    result = CliRunner().invoke(app, ["search-selftest", "--engine", "bing"])
    assert result.exit_code == 0, result.output
    assert "bing" in result.output and "ok" in result.output
    result = CliRunner().invoke(app, ["search-selftest"])
    assert result.exit_code == 0, result.output
    assert "unverified" in result.output
