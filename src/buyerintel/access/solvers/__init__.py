"""access/solvers/ - the CAPTCHA solvers (05_M10 section 9).

- `chain.py` - `solve(challenge, ctx)` walks `captcha.order` (9.2):
  skips for no_key / unsupported / quota / demoted (the reason recorded),
  a SolverError moves to the next solver, every call writes a
  captcha_solve row (the M10.1.3 ledger), nothing solved = Unsolved.
- `nopecha.py` - the NopeCHA Token API adapter (9.3; its CURRENT
  developer documentation confirmed the /v1/ endpoints, 2026-12-02).
- `task_api.py` (M10.4.5) - the generic task-API client for the paid
  providers; `llm_vision.py` (M10.4.6) - image CAPTCHAs through the LLM.

Solver traffic is DIRECT (S1): the solvers build their own httpx client
with no proxy - free credits are unavailable from high-risk IPs anyway
(NopeCHA's docs).
"""
from __future__ import annotations
