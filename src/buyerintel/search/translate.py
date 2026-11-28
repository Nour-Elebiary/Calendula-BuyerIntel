"""Translation (spec section 8): offline first, LLM second.

Engine order and activation live in `config/translation.yaml`; the default is
`none` (no translation happens) until the user installs Argos Translate or
points LibreTranslate at a self-hosted instance.

s8.4 (M9.5.2): successful translations are cached in `llm_cache` (provider
'translate', model = the engine) when the caller passes a session - a repeat
translation never hits the engine again.
"""

from __future__ import annotations

import hashlib

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from buyerintel.config import load_yaml


def _config() -> dict:
    return load_yaml("translation.yaml")


def _cache_key(engine: str, text: str, target_language: str) -> str:
    return hashlib.sha256(f"translate|{engine}|{target_language}|{text}".encode()).hexdigest()


def _cache_get(session: Session, engine: str, text: str, target_language: str) -> str | None:
    from buyerintel.db.models import LlmCache

    row = session.scalar(
        select(LlmCache).where(
            LlmCache.provider == "translate",
            LlmCache.model == engine,
            LlmCache.prompt_hash == _cache_key(engine, text, target_language),
        )
    )
    return row.response_text if row is not None else None


def _cache_put(
    session: Session, engine: str, text: str, target_language: str, response: str
) -> None:
    from buyerintel.db.models import LlmCache

    session.add(
        LlmCache(
            provider="translate",
            model=engine,
            task="multilingual",
            prompt_hash=_cache_key(engine, text, target_language),
            response_text=response,
        )
    )


def translate(
    text: str, target_language: str, *, llm_router=None, session: Session | None = None
) -> str | None:
    """Translate `text` to a target language code (e.g. 'de').

    Returns None when no engine is configured or every engine fails - the
    caller falls back to the English query, never blocks. With `session`,
    successful translations are cached in `llm_cache` (s8.4).
    """
    cfg = _config()
    engine = str(cfg.get("engine") or "none").lower()
    if engine == "none" or not text:
        return None
    if session is not None:
        cached = _cache_get(session, engine, text, target_language)
        if cached is not None:
            return cached
    result: str | None = None
    if engine == "argos":
        result = _argos(text, target_language)
    elif engine == "libretranslate":
        result = _libretranslate(text, target_language, cfg)
    elif engine == "llm":
        if llm_router is None:
            return None
        try:
            result = llm_router.complete(
                f"Translate to {target_language}. Reply with the translation only:\n{text}",
                task="multilingual",
                max_tokens=256,
            )
        except Exception:  # noqa: BLE001 - translation must never block a search
            return None
    if result and session is not None:
        _cache_put(session, engine, text, target_language, result)
    return result


def _argos(text: str, target_language: str) -> str | None:
    try:
        import argostranslate.translate  # heavy, optional install
    except ImportError:
        return None
    try:
        return argostranslate.translate.translate("en", target_language, text)
    except Exception:  # noqa: BLE001 - missing language pack etc.
        return None


def _libretranslate(text: str, target_language: str, cfg: dict) -> str | None:
    base = str(cfg.get("libretranslate_url") or "").rstrip("/")
    if not base:
        return None
    try:
        response = httpx.post(
            f"{base}/translate",
            json={"q": text, "source": "en", "target": target_language, "format": "text"},
            timeout=30,
        )
        response.raise_for_status()
        return response.json().get("translatedText")
    except (httpx.HTTPError, ValueError):
        return None
