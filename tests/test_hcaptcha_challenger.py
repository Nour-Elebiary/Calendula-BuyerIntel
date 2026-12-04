"""The hcaptcha_challenger solver rung (the owner's adoption,
2026-12-04): the hCaptcha specialist that fills the hole NopeCHA left
(endpoint discontinued Oct 2026, HTTP 410).

Unlike the token rungs, this library solves INSIDE a browser page: it
opens the challenge's page_url itself (Playwright, async chromium),
drives the hCaptcha widget through QIN2DIM's AgentV (Gemini vision on
the owner's key), and reads the injected token from the page's
`h-captcha-response` field. The introspected surface (capture log,
2026-12-04): AgentV(page, AgentConfig) + `await wait_for_challenge()`
-> ChallengeSignal; AgentConfig carries GEMINI_API_KEY and
EXECUTION_TIMEOUT.

A7: no browser, no network - the tests fake the launcher, the page,
and the agent.
"""

from __future__ import annotations

import pytest

from buyerintel.access.types import Challenge, SolverError


def _challenge() -> Challenge:
    return Challenge(kind="hcaptcha",
                     page_url="https://acme.example/protected",
                     extra={"sitekey": "sk-1"})


class _FakePage:
    def __init__(self, token="P1AAC"):
        self._token = token
        self.url = "https://acme.example/protected"
        self.payload = {}

    async def goto(self, url, **kw):
        self.payload["goto"] = url
        return None

    async def input_value(self, selector, **kw):
        self.payload["selector"] = selector
        return self._token

    async def close(self):
        self.payload["closed"] = True


class _FakeAgent:
    def __init__(self, record, page, agent_config):
        record["config"] = agent_config
        record["page"] = page

    async def wait_for_challenge(self):
        return "ChallengeSignal.CHALLENGE_SUCCESS"


class _FakeBrowserCtx:
    def __init__(self, page):
        self._page = page

    async def new_page(self):
        return self._page

    async def close(self):
        pass


class _FakePlaywright:
    def __init__(self, record, page):
        self.chromium = type("C", (), {"launch": lambda **kw:
                                       _FakeLaunch(record, page)})()


class _FakeLaunch:
    def __init__(self, record, page):
        self.record = record
        self.record["page"] = page

    async def __aenter__(self):
        return _FakeBrowserCtx(self.record["page"])

    async def __aexit__(self, *a):
        return False


def _solver(monkeypatch, *, token="P1AAC", key="gk-1"):
    import buyerintel.access.solvers.hcaptcha_challenger as mod

    record = {}
    page = _FakePage(token=token)

    monkeypatch.setattr(mod, "_import_hcc",
                        lambda: type("M", (), {"AgentV":
                                               lambda *a, **kw:
                                               _FakeAgent(record,
                                                          kw.get("page"),
                                                          kw.get(
                                                              "agent_config")),
                                               "AgentConfig":
                                               lambda *a, **kw:
                                               type("AC", (), kw)(),
                                               "ChallengeSignal":
                                               type("CS", (), {
                                                   "CHALLENGE_SUCCESS":
                                                   "ChallengeSignal."
                                                   "CHALLENGE_SUCCESS"})()})())
    monkeypatch.setattr(mod, "_launch_chromium",
                        lambda timeout_s: _FakeLaunch(record, page))
    monkeypatch.setattr(mod, "_gemini_key", lambda: key)
    from buyerintel.access.solvers.hcaptcha_challenger import HcaptchaChallengerSolver

    return HcaptchaChallengerSolver(), record, page


def test_supports_only_hcaptcha():
    from buyerintel.access.solvers.hcaptcha_challenger import HcaptchaChallengerSolver

    s = HcaptchaChallengerSolver()
    assert s.supports(_challenge()) is True
    assert s.supports(Challenge(kind="generic_image_captcha",
                                page_url="https://x.example")) is False
    assert s.supports(Challenge(kind="cloudflare_turnstile",
                                page_url="https://x.example")) is False


def test_solve_opens_the_page_and_reads_the_token(monkeypatch):
    solver, record, page = _solver(monkeypatch)
    out = solver.solve(_challenge(), ctx=None)
    assert out.kind == "token"
    assert out.value == "P1AAC"
    assert out.provider == "hcaptcha_challenger"
    assert page.payload["goto"] == "https://acme.example/protected"
    assert "h-captcha-response" in page.payload["selector"]
    assert record["config"].GEMINI_API_KEY == "gk-1"


def test_missing_gemini_key_is_an_honest_error(monkeypatch):
    solver, record, page = _solver(monkeypatch, key=None)
    with pytest.raises(SolverError):
        solver.solve(_challenge(), ctx=None)


def test_no_token_after_a_pass_is_an_error(monkeypatch):
    solver, record, page = _solver(monkeypatch, token="")
    with pytest.raises(SolverError):
        solver.solve(_challenge(), ctx=None)


def test_the_package_is_registered_in_the_chain():
    """The rung is in the registry, the order sits it before the paid
    vendors, and it has no key_secret (the Gemini key is its own)."""
    from buyerintel.access.solvers.chain import _REGISTRY
    from buyerintel.config import load_yaml

    assert "hcaptcha_challenger" in _REGISTRY
    cfg = (load_yaml("access.yaml").get("captcha") or {})
    order = cfg["order"]
    assert "hcaptcha_challenger" in order
    assert order.index("llm_vision") < order.index("hcaptcha_challenger")
    assert order.index("hcaptcha_challenger") < order.index("capsolver")
    pcfg = (cfg.get("providers") or {}).get("hcaptcha_challenger") or {}
    assert pcfg.get("kind") == "hcaptcha_challenger"
    assert "key_secret" not in pcfg
