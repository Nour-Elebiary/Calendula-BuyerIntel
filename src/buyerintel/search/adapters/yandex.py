"""Yandex adapter (04_M9 s8.2, task M9.5.4d) - UNVERIFIED.

Capture attempt 2026-11-28: every light/impersonation request redirected
to `showcaptchafast` (the spec anticipates this: CAPTCHA pages are
frequent - classify as blocked, let health decay move on). No fixture ->
no parser (R3). Region via the `lr` parameter and Russian/Turkish queries
arrive with the routing task (M9.5.6).
"""

from __future__ import annotations

from buyerintel.search.adapters.unverified import UnverifiedAdapter


class YandexAdapter(UnverifiedAdapter):
    name = "yandex"
    _detail = (
        "no response fixture (every request redirected to showcaptchafast - blocked, per s8.2)"
    )
