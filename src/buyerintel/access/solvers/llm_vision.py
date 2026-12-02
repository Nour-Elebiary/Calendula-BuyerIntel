"""access/solvers/llm_vision.py - image CAPTCHAs through the LLM (05_M10
section 9.3's llm_vision bullet, task M10.4.6 (S2)).

For `generic_image_captcha` ONLY - it never attempts image-grid
challenges. The section-10 client hands the image over
(challenge.extra['image_b64'], base64 - the same convention the
task_api client uses); the solver asks the LLM router for the
CHARACTERS ONLY (schema={'text': str}), validates the answer's length
and character set against access.yaml's `captcha.llm_vision`
{min_len, max_len, charset} (the seeded config: 1 / 12 / alnum), and
returns Solution(kind='text'). An implausible answer is a SolverError -
never submitted (the chain records the failure; the demotion rule -
last 20 solves more than 60 percent reported_bad, from section 9.4's
marking - takes the provider out of the chain for 24 hours via the
M10.1.3 ledger).

The image path sends ONLY the CAPTCHA image to the LLM provider - never
a page or any other data (9.3). The image rides the router's
`images=[bytes]` (M10.4.6), honored only by `vision: true` providers
(Gemini first; its OpenAI-compat image-input documentation opened
2026-12-02 - content parts with base64 data URLs; a Free usage tier
exists with per-model RPM/TPM/RPD).
"""
from __future__ import annotations

import base64
import logging
import string
import time
from typing import TYPE_CHECKING

from buyerintel.access.types import Challenge, Solution, SolverError

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

# charset names -> allowed characters (the config's captcha.llm_vision
# charset value; an UNKNOWN name falls back to the strictest, alnum)
CHARSETS = {
    "alnum": string.ascii_letters + string.digits,
    "digits": string.digits,
    "lower": string.ascii_lowercase,
    "upper": string.ascii_uppercase,
}

PROMPT = ("Transcribe the characters shown in this CAPTCHA image. "
          "Reply with the characters ONLY - no words, no explanation.")


class LlmVisionSolver:
    """9.2's Solver protocol over the LLM router's vision path."""

    name = "llm_vision"

    def __init__(self, *, router=None, session: Session | None = None,
                 task: str = "bulk_extraction", min_len: int = 1,
                 max_len: int = 12, charset: str = "alnum"):
        self._router = router
        self._session = session
        self.task = task
        self.min_len = min_len
        self.max_len = max_len
        self.charset = CHARSETS.get(charset, CHARSETS["alnum"])

    def _router_or_raise(self):
        if self._router is None:
            if self._session is None:
                raise SolverError("llm_vision has no router or session")
            from buyerintel.llm.router import LLMRouter

            self._router = LLMRouter(self._session)
        return self._router

    def supports(self, challenge: Challenge) -> bool:
        # generic_image_captcha ONLY - never image-grid challenges (9.3)
        return challenge.kind == "generic_image_captcha"

    def solve(self, challenge: Challenge, ctx) -> Solution:
        started = time.monotonic()
        image_b64 = (challenge.extra or {}).get("image_b64")
        if not image_b64:
            raise SolverError(
                "llm_vision needs the CAPTCHA image "
                "(challenge.extra['image_b64'], base64)")
        image = base64.b64decode(image_b64)
        router = self._router_or_raise()
        answer = router.complete_json(
            PROMPT, schema={"text": str}, task=self.task, images=[image])
        text = str((answer or {}).get("text") or "").strip()
        if not (self.min_len <= len(text) <= self.max_len):
            raise SolverError(
                f"implausible answer length {len(text)} "
                f"(expected {self.min_len}-{self.max_len} characters): "
                f"not submitted")
        if any(ch not in self.charset for ch in text):
            raise SolverError(
                "implausible answer characters (charset violation): "
                "not submitted")
        return Solution(kind="text", value=text, provider=self.name,
                        task_id=None,
                        ms=int((time.monotonic() - started) * 1000))
