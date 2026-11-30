"""REDACT tests (05_M10 rule A3, task M10.0.2 - tests BEFORE the module).

`buyerintel.redact.redact(text)` masks API keys, bearer tokens, user:pass@
in URLs and query-string or name/value secrets (key/token/password), so no
secret ever reaches a log file, a stored error text or the console. The
logging filter from logging_setup is covered too: every handler gets it, so
records from child loggers are redacted as well.
"""
from __future__ import annotations

import logging

from buyerintel.redact import RedactFilter, redact

# ------------------------------------------------------------- URL creds

def test_url_user_pass_masked_username_kept():
    out = redact("fetch via http://alice:s3cret-pw@proxy.example:8080 now")
    assert "s3cret-pw" not in out
    assert "alice" in out
    assert "proxy.example:8080" in out


def test_url_user_pass_all_schemes():
    for scheme in ("http", "https", "socks5"):
        out = redact(f"{scheme}://u:p@h1:9")
        assert ":p@" not in out
        assert "u:***@h1:9" in out


def test_url_without_credentials_untouched():
    text = "https://www.google.com/search?q=herbs"
    assert redact(text) == text


# ---------------------------------------------------------- bearer tokens

def test_bearer_token_masked():
    out = redact("Authorization: Bearer abc123def456ghi789 jkl")
    assert "abc123def456ghi789" not in out
    assert "Bearer ***" in out


def test_bearer_lowercase_and_short_values_kept():
    # 'Bearer x' (a 1-char value) is not a token-shaped secret
    assert redact("bearer x") == "bearer x"


# ----------------------------------------------------- query-string keys

def test_query_keys_named_key_token_password_masked():
    text = ("https://api.example/v1/search?key=K1234567890&token=T9876543210"
            "&password=P5555555555&q=herbs")
    out = redact(text)
    assert "K1234567890" not in out
    assert "T9876543210" not in out
    assert "P5555555555" not in out
    assert "key=***" in out and "token=***" in out and "password=***" in out
    assert "q=herbs" in out          # unrelated params survive


# ------------------------------------------------- named secret values

def test_named_secret_values_masked():
    text = ("nopecha_api_key=abc123def456789\n"
            "api_key: Zx91kK7mNpQrSt2U\n"
            'password = "hunter2hunter2"\n'
            "access_token=eyJhbGciOiJIUzI1NiJ9")
    out = redact(text)
    for secret in ("abc123def456789", "Zx91kK7mNpQrSt2U",
                   "hunter2hunter2", "eyJhbGciOiJIUzI1NiJ9"):
        assert secret not in out, secret
    assert "nopecha_api_key=***" in out
    assert "api_key: ***" in out


def test_key_names_are_not_masked():
    """`key_secret: twocaptcha_api_key` names a config slot, it is not a
    secret - the value survives so logs stay readable (A3's intent)."""
    text = "key_secret: twocaptcha_api_key; next: brave_api_key"
    assert redact(text) == text


def test_sk_style_keys_masked():
    out = redact("using sk-proj-abc123def456GHI today")
    assert "sk-proj-abc123def456GHI" not in out
    assert "***" in out


def test_ordinary_text_untouched():
    text = ("scraped 14 rows from the key suppliers page; token of appreciation; "
            "monkey=business")
    assert redact(text) == text


def test_redacted_text_is_stable_when_rerun():
    once = redact("http://u:p@h1:9?key=K1234567890")
    assert redact(once) == once      # idempotent


def test_redact_never_raises():
    assert redact("") == ""
    assert redact(None) is None or redact(None) == "None"  # type: ignore[arg-type]


# ------------------------------------------------------------ the filter

def test_filter_redacts_msg_and_args():
    f = RedactFilter()
    record = logging.LogRecord(
        "buyerintel.test", logging.INFO, __file__, 1,
        "connect via %s (key=%s)", ("http://u:p@h1:9", "abc123def456789"), None)
    assert f.filter(record) is True
    text = record.getMessage()
    assert ":p@" not in text
    assert "abc123def456789" not in text


def test_setup_logging_attaches_the_filter(tmp_path):
    from buyerintel.logging_setup import setup_logging

    logger = setup_logging("redact-gate", path=tmp_path / "r.log")
    assert any(isinstance(fl, RedactFilter)
               for h in logger.handlers for fl in h.filters)
    logger.info("proxy http://alice:s3cret-pw@h1:9 key=K1234567890")
    for h in logger.handlers:
        h.flush()
    logged = "\n".join(
        p.read_text(encoding="utf-8")
        for p in tmp_path.glob("r.log*"))
    assert "s3cret-pw" not in logged
    assert "K1234567890" not in logged
    assert "alice" in logged
