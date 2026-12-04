"""access/solvers/local_ocr.py - the FULLY-LOCAL captcha solver rung
(the owner's adoption, 2026-12-04: ddddocr, MIT, ONNX on CPU).

The FIRST rung in config/access.yaml's `captcha.order` - before every
vendor. No vendor, no key, no quota: the only limits are the machine's
CPU and the solver's accuracy (~85-95% on standard-font text
CAPTCHAs). This is what "uncapped" means for the chain's first
response: a wrong-or-implausible read falls through to nopecha ->
llm_vision -> the task_api vendors, all still in the order.

The surface is introspected on the installed wheel (capture log,
2026-12-04): `DdddOcr(show_ad=False)` (the ad prints are silenced),
`.classification(img) -> str` for text CAPTCHAs; `.detection(img)` and
`.slide_match(...)` exist for click/slider challenges - this rung
covers `generic_image_captcha` (text) ONLY, exactly like llm_vision;
the click/slider kinds stay with the vendor rungs until a challenge
kind needs them (the introspection is logged for that day).

The answer validation mirrors llm_vision (min/max length + the
charset from access.yaml's `captcha.local_ocr`): an implausible read
is a SolverError - never submitted, the chain falls through.

The package is an OPTIONAL dependency (the `captcha-local` extra):
missing at build time = the rung stays unbuilt and the chain records
an honest skip - never a crash (A7: the tests fake `_import_dddd`).
"""
from __future__ import annotations

import base64
import logging
import time

from buyerintel.access.solvers.llm_vision import CHARSETS
from buyerintel.access.types import Challenge, Solution, SolverError

log = logging.getLogger(__name__)


def _import_dddd():
    """The lazy import seam (monkeypatched in the tests; build_solvers
    turns a ModuleNotFoundError into an unbuilt rung)."""
    import ddddocr

    return ddddocr


class LocalOcrSolver:
    """The 9.2 Solver protocol over the local ONNX model (no vendor)."""

    name = "local_ocr"

    def __init__(self, *, min_len: int = 1, max_len: int = 12,
                 charset: str = "alnum"):
        self.min_len = min_len
        self.max_len = max_len
        self.charset = CHARSETS.get(charset, CHARSETS["alnum"])
        self._dddd = _import_dddd().DdddOcr(show_ad=False)

    def supports(self, challenge: Challenge) -> bool:
        # generic_image_captcha ONLY (the same scope as llm_vision)
        return challenge.kind == "generic_image_captcha"

    def solve(self, challenge: Challenge, ctx) -> Solution:
        started = time.monotonic()
        image_b64 = (challenge.extra or {}).get("image_b64")
        if not image_b64:
            raise SolverError(
                "local_ocr needs the CAPTCHA image "
                "(challenge.extra['image_b64'], base64)")
        image = base64.b64decode(image_b64)
        text = str(self._dddd.classification(image) or "").strip()
        if not text:
            raise SolverError("local_ocr read nothing from the image: "
                              "not submitted")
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
