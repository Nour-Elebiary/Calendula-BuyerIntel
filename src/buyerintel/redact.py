"""Secret redaction (05_M10 rule A3, task M10.0.2).

Every log message and every stored error text passes through
``redact(text)`` before it is written, so API keys, bearer tokens, proxy
credentials (``user:pass@``) and query-string secrets never reach a log
file, the console or the database.

What is masked (exactly A3's four cases, plus OpenAI-shaped keys):

- ``scheme://user:password@host``  -> ``scheme://user:***@host``
- ``Bearer <token>``               -> ``Bearer ***``
- query parameters named key/token/password/apikey/api_key/access_token/
  client_secret (case-insensitive) -> ``<name>=***``
- name/value pairs whose NAME has a secret-word COMPONENT (``api_key``,
  ``token``, ``password``, ``secret``, ``apikey``, ...):
  ``nopecha_api_key=...``, ``api_key: ...``, ``password = "..."`` -> ``***``
- ``sk-``-style keys (OpenAI-shaped) -> ``***``

The value-side heuristic keeps logs readable: a value that is itself a
KEY NAME (word characters with at least one underscore, e.g.
``twocaptcha_api_key``) is left alone - naming a config slot is not
leaking a secret. Everything else that is 8+ characters is masked.
Redaction is idempotent and never raises. Prose like 'the key suppliers
page' or 'a token of appreciation' is not touched: there is no ``=`` or
``:`` after the word, so nothing looks like a secret value.
"""
from __future__ import annotations

import logging
import re

MASK = "***"

# scheme://user:password@host - keep the user, mask the password
_URL_CRED_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9+.-]*://[^/\s:@]+:)([^@\s/]+)@")
# Authorization: Bearer <token>
_BEARER_RE = re.compile(
    r"\b(Bearer)\s+[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE)
# ?key=...&token=... in a URL query string
_QUERY_RE = re.compile(
    r"([?&])(key|token|password|apikey|api_key|access_token|client_secret)"
    r"=([^&\s\"']+)", re.IGNORECASE)
# name[=:] value; the NAME must have a secret-word component (checked in
# the callback), and the value cannot contain &, ?, = or punctuation, so
# the match never eats the rest of a log line
_NAMED_RE = re.compile(
    r"\b([A-Za-z][A-Za-z0-9_]*)(\s*[=:]\s*)([\"']?)([^\s\"',;:=&?]+)\3")
# OpenAI-style keys
_SK_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{8,}")

# a value that is itself a KEY NAME (word chars, at least one underscore)
_NAME_LIKE_RE = re.compile(r"\A[A-Za-z0-9]+_[A-Za-z0-9_]*\Z")

_SECRET_COMPONENTS = frozenset(
    {"key", "apikey", "token", "password", "passwd", "secret"})


def _is_secret_name(name: str) -> bool:
    parts = name.lower().split("_")
    return any(p in _SECRET_COMPONENTS for p in parts)


def _mask_named(m: re.Match) -> str:
    name, sep, quote, value = m.group(1), m.group(2), m.group(3), m.group(4)
    if len(value) < 8:
        return m.group(0)
    if _NAME_LIKE_RE.match(value):
        return m.group(0)              # a key NAME, not a secret
    if not _is_secret_name(name):
        return m.group(0)
    return f"{name}{sep}{quote}{MASK}{quote}"


def redact(text: str | None) -> str | None:
    """Mask every secret-shaped substring of ``text``. Never raises."""
    if text is None:
        return None
    try:
        out = _URL_CRED_RE.sub(r"\g<1>" + MASK + "@", text)
        out = _BEARER_RE.sub(r"\1 " + MASK, out)
        out = _QUERY_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}={MASK}", out)
        out = _NAMED_RE.sub(_mask_named, out)
        out = _SK_RE.sub(MASK, out)
        return out
    except Exception:  # noqa: BLE001 - redaction must never break logging
        return text


class RedactFilter(logging.Filter):
    """A logging filter that rewrites the record's message through
    ``redact``. Attach to HANDLERS (not to the logger): handler filters
    apply to records from child loggers too, logger filters do not."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = redact(record.getMessage()) or record.msg
            record.args = ()
        except Exception as exc:  # noqa: BLE001 - never lose the record
            # a warning, not a raise: the record must still go out. If this
            # log call itself fails the filter, the nested pass-through
            # terminates (no recursion).
            logging.getLogger("buyerintel.redact").warning(
                "redact failed on a log record: %s", exc)
        return True
