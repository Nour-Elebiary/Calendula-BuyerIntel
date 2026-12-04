"""search/translate.py tests (04_M9 s8.4, task M9.5.2 - tests BEFORE use).

The translator is offline-first (argos / self-hosted libretranslate), LLM
second, and never blocks a search: no engine or every failure -> None and
the caller keeps the English query. Per the spec the translations are
cached in llm_cache.
"""

from __future__ import annotations

import sys

import pytest
from sqlalchemy import select

import buyerintel.search.translate as tr
from buyerintel.db.models import LlmCache

# ----------------------------------------------------------------- engines


def test_default_engine_none_returns_none():
    """The shipped config is engine: argos (the owner's adoption,
    2026-12-04) - without the language PACK argos returns None (the
    honest miss) and English stays the fallback; with the `translation`
    extra + the packs installed the translations flow (the planner's
    translated variants)."""
    # argos with no packs installed -> None, never an exception
    assert tr.translate("importer", "xx_unsupported") is None


def test_engine_is_argos_in_the_shipped_config():
    from buyerintel.config import load_yaml

    assert load_yaml("translation.yaml")["engine"] == "argos"


def test_empty_text_returns_none(monkeypatch):
    monkeypatch.setattr(tr, "_config", lambda: {"engine": "llm"})
    assert tr.translate("", "de") is None


def test_libretranslate_without_url_returns_none(monkeypatch):
    monkeypatch.setattr(tr, "_config", lambda: {"engine": "libretranslate"})
    assert tr.translate("importer", "de") is None


def test_libretranslate_translates_and_fails_soft(monkeypatch):
    monkeypatch.setattr(
        tr,
        "_config",
        lambda: {"engine": "libretranslate", "libretranslate_url": "http://localhost:5000"},
    )
    calls = []

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"translatedText": "Importeur"}

    def fake_post(url, json=None, timeout=None):
        calls.append((url, json))
        return FakeResponse()

    monkeypatch.setattr(tr.httpx, "post", fake_post)
    assert tr.translate("importer", "de") == "Importeur"
    assert calls[0][0] == "http://localhost:5000/translate"
    assert calls[0][1]["target"] == "de"

    def boom(url, json=None, timeout=None):
        raise tr.httpx.ConnectError("down")

    monkeypatch.setattr(tr.httpx, "post", boom)
    assert tr.translate("importer", "de") is None


def test_llm_engine_needs_router(monkeypatch):
    monkeypatch.setattr(tr, "_config", lambda: {"engine": "llm"})
    assert tr.translate("importer", "de") is None  # no router -> None

    class Boom:
        def complete(self, *a, **kw):
            raise RuntimeError("no keys")

    assert tr.translate("importer", "de", llm_router=Boom()) is None


def test_llm_engine_translates(monkeypatch):
    monkeypatch.setattr(tr, "_config", lambda: {"engine": "llm"})
    calls = []

    class FakeRouter:
        def complete(self, prompt, **kwargs):
            calls.append((prompt, kwargs))
            return "Importeur"

    out = tr.translate("importer", "de", llm_router=FakeRouter())
    assert out == "Importeur"
    assert "importer" in calls[0][0] and "de" in calls[0][0]
    assert calls[0][1]["task"] == "multilingual"


def test_argos_missing_pack_returns_none(monkeypatch):
    monkeypatch.setattr(tr, "_config", lambda: {"engine": "argos"})
    monkeypatch.setitem(sys.modules, "argostranslate", None)
    monkeypatch.setitem(sys.modules, "argostranslate.translate", None)
    assert tr.translate("importer", "de") is None


# ---------------------------------------------------------------- llm_cache


def test_translations_cached_in_llm_cache(session, monkeypatch):
    """Spec s8.4: translations are cached in llm_cache - a second identical
    translation must not hit the engine again."""
    monkeypatch.setattr(tr, "_config", lambda: {"engine": "llm"})
    calls = []

    class FakeRouter:
        def complete(self, prompt, **kwargs):
            calls.append(prompt)
            return f"T:{prompt.splitlines()[-1]}"

    first = tr.translate("importer", "de", llm_router=FakeRouter(), session=session)
    session.commit()
    second = tr.translate("importer", "de", llm_router=FakeRouter(), session=session)
    assert first == "T:importer" and second == first
    assert len(calls) == 1  # engine hit once
    rows = session.scalars(select(LlmCache)).all()
    assert len(rows) == 1
    assert rows[0].provider == "translate" and rows[0].model == "llm"

    # a different language is a different cache entry
    third = tr.translate("importer", "fr", llm_router=FakeRouter(), session=session)
    assert third == "T:importer"
    assert len(calls) == 2


def test_cache_hit_does_not_need_a_router(session, monkeypatch):
    """A cached translation works even when the engine itself is down."""
    monkeypatch.setattr(tr, "_config", lambda: {"engine": "llm"})

    class FakeRouter:
        def complete(self, prompt, **kwargs):
            return "Importeur"

    tr.translate("wholesaler", "nl", llm_router=FakeRouter(), session=session)
    session.commit()

    class Down:
        def complete(self, prompt, **kwargs):
            raise RuntimeError("down")

    out = tr.translate("wholesaler", "nl", llm_router=Down(), session=session)
    assert out == "Importeur"


@pytest.mark.parametrize("bad", [None, ""])
def test_untranslatable_inputs_return_none(session, bad):
    assert tr.translate(bad, "de", session=session) is None
