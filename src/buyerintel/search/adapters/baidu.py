"""Baidu adapter (04_M9 s8.2, task M9.5.4e) - UNVERIFIED.

Capture attempt 2026-11-28: light HTTP AND the scrapling impersonation
both redirected to Baidu's seccaptcha (bioc-static) page - with the
English query AND with the spec-mandated Chinese query
(香草 进口商). No fixture -> no parser (R3). Redirect-URL resolution
(`Fetcher.get(url, follow_redirects=True)` to the final response URL)
will be written when a real fixture exists.
"""

from __future__ import annotations

from buyerintel.search.adapters.unverified import UnverifiedAdapter


class BaiduAdapter(UnverifiedAdapter):
    name = "baidu"
    _detail = (
        "no response fixture (seccaptcha redirect on EN and ZH queries, light and impersonation)"
    )
