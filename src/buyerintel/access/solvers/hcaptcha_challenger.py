"""access/solvers/hcaptcha_challenger.py - the hCaptcha specialist rung
(the owner's adoption, 2026-12-04: QIN2DIM/hcaptcha-challenger, GPL-3.0
- INTERNAL USE, never distribute).

Fills the hole NopeCHA left (its hCaptcha endpoint was discontinued
Oct 2026, HTTP 410 - the capture log). Unlike the token rungs, this
library solves INSIDE a browser page: the solver opens the challenge's
page_url itself (Playwright async chromium, headless), passes the page
to QIN2DIM's AgentV (multimodal vision on the owner's GEMINI_API_KEY),
waits for the challenge flow, and reads the injected token from the
page's `h-captcha-response` field. The challenge types the agent
handles (its own capability table): binary image labels, point
selection, drag-drop.

Requirements (the honest-skip pattern, never a crash):
- the package (the `stealth-hcaptcha` extra) - missing = SolverError,
- a Gemini key (secrets gemini_api_key, exported to GEMINI_API_KEY for
  the lib's settings) - missing = SolverError,
- the Playwright chromium binary (`playwright install chromium` - the
  owner's one-time step, SETUP_KEYS_GUIDE.md).

GPL-3.0 NOTE: internal use does not trigger the copyleft obligation;
distributing software that includes this package would. The pipeline
never distributes.

A7: the tests fake the launcher, the page, and the agent (no browser,
no network).
"""
from __future__ import annotations

import asyncio
import logging
import time

from buyerintel.access.types import Challenge, Solution, SolverError

log = logging.getLogger(__name__)

# the field the hCaptcha widget writes the token into (the vendor's
# documented widget markup - tests/fixtures/challenges/hcaptcha/)
TOKEN_SELECTOR = "textarea[name='h-captcha-response']"


def _import_hcc():
    """The lazy import seam (monkeypatched in the tests)."""
    import hcaptcha_challenger as hcc

    return hcc


def _gemini_key() -> str | None:
    """The owner's Gemini key from secrets (never logged - A3)."""
    from buyerintel.access.config import get_secret

    return get_secret("gemini_api_key")


def _launch_chromium(timeout_s: float):
    """The async chromium launcher seam (monkeypatched in the tests)."""
    from playwright.async_api import async_playwright

    return async_playwright().chromium.launch(headless=True)


async def _solve_in_browser(url: str, key: str, *, timeout_s: float = 60.0) -> str:
    """The browser flow: open the page, run the agent's
    wait_for_challenge, read the injected token. Raises SolverError on
    a pass-without-token (never a fake verification)."""
    hcc = _import_hcc()
    async with _launch_chromium(timeout_s) as browser:
        page = await browser.new_page()
        try:
            await page.goto(url, timeout=int(timeout_s * 1000))
            agent = hcc.AgentV(
                page=page,
                agent_config=hcc.AgentConfig(
                    GEMINI_API_KEY=key,
                    EXECUTION_TIMEOUT=int(timeout_s)))
            await agent.wait_for_challenge()
            token = await page.input_value(TOKEN_SELECTOR)
        finally:
            await page.close()
    if not token:
        raise SolverError("hcaptcha_challenger: no token in the page's "
                          "h-captcha-response after the flow")
    return token


class HcaptchaChallengerSolver:
    """The 9.2 Solver protocol over hcaptcha-challenger's agent."""

    name = "hcaptcha_challenger"

    def supports(self, challenge: Challenge) -> bool:
        # hCaptcha ONLY (the vendor fact: NopeCHA's hCaptcha endpoint is
        # discontinued; this rung is the free path for that kind)
        return challenge.kind == "hcaptcha"

    def solve(self, challenge: Challenge, ctx) -> Solution:
        started = time.monotonic()
        url = challenge.page_url
        if not url:
            raise SolverError("hcaptcha_challenger needs the challenge's "
                              "page_url (the widget must be on it)")
        key = _gemini_key()
        if not key:
            raise SolverError("hcaptcha_challenger has no Gemini key "
                              "(secrets gemini_api_key) - the agent "
                              "runs on the owner's key")
        try:
            _import_hcc()
        except ImportError as exc:
            raise SolverError("hcaptcha_challenger not installed (the "
                              "stealth-hcaptcha extra)") from exc
        token = asyncio.run(_solve_in_browser(url, key))
        return Solution(kind="token", value=token, provider=self.name,
                        task_id=None,
                        ms=int((time.monotonic() - started) * 1000))
