"""Brave adapter (04_M9 s8.2, task M9.5.4c) - UNVERIFIED.

Capture attempt 2026-11-28: light HTTP -> 429; scrapling impersonation ->
a challenge page; the browser rung returned a 241KB page whose results
feed is JS-rendered (no parseable result links, only hackerone/status
footers). No fixture -> no parser (R3). An optional API path exists (a
`brave_api_key` in secrets, endpoint/header to be verified from Brave's
current docs before coding) - none configured today.
"""

from __future__ import annotations

from buyerintel.search.adapters.unverified import UnverifiedAdapter


class BraveAdapter(UnverifiedAdapter):
    name = "brave"
    _detail = (
        "no response fixture (light=429, impersonation=challenge, "
        "browser page JS-rendered); optional API needs brave_api_key"
    )
