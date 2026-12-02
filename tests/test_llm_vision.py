"""LLM VISION SOLVER tests (05_M10 section 9.3's llm_vision bullet +
task M10.4.6 (S2) - tests BEFORE the code).

- `LLMRouter.complete_json(..., images=[bytes])`: honored ONLY by
  providers with `vision: true` in config/providers.yaml (Gemini first;
  its OpenAI-compat image-input documentation opened 2026-12-02: the
  user message becomes OpenAI-style content parts - text + image_url
  with a base64 data URL). Providers without the flag are dropped from
  the chain. Images BYPASS the response cache (a captcha image varies
  per request - a cache hit would replay a WRONG token).
- `access/solvers/llm_vision.py`: for generic_image_captcha ONLY (it
  never attempts image-grid challenges); asks for the characters only
  (schema={'text': str}); validates length + charset against
  access.yaml's captcha.llm_vision {min_len, max_len, charset}; an
  implausible answer is a SolverError (the chain records the failure
  and the demotion rule - 20 solves, >60 percent reported_bad - takes
  it out via the ledger).

THE ACCEPTANCE: tests with a fake provider and the demotion rule;
existing router tests unchanged (the full suite proves it). A7: no
network - the router tests monkeypatch httpx.post, the solver tests
inject a fake router.
"""
from __future__ import annotations

import base64
import json
from datetime import timedelta
from types import SimpleNamespace

import pytest

from buyerintel.access.types import Challenge, Solution, SolverError, Unsolved
from buyerintel.timeutil import utcnow

NOW = utcnow() + timedelta(hours=1)
PNG_BYTES = b"\x89PNG fake image bytes"


def _challenge(extra=None):
    return Challenge(kind="generic_image_captcha",
                     page_url="https://old.example/login",
                     sitekey=None, extra=extra or {})


def _cfg():
    return {"providers": {
        "groq": {"enabled": True, "base_url": "http://127.0.0.1:1",
                 "key_env": "GROQ_API_KEY",
                 "models": {"bulk_extraction": "m1", "default": "m1"}},
        "gemini": {"enabled": True, "base_url": "http://127.0.0.1:1",
                   "key_env": "GEMINI_API_KEY", "vision": True,
                   "models": {"bulk_extraction": "gem-v", "default": "gem-v"}},
    }, "task_routing": {"bulk_extraction": ["groq", "gemini"]},
        "router": {}}


def _fake_response(text: str):
    return SimpleNamespace(
        status_code=200,
        raise_for_status=lambda: None,
        json=lambda: {"choices": [
            {"message": {"content": json.dumps({"text": text})}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1}})


# --------------------------------------------------- the router's images=

def test_images_ride_the_openai_compat_content_parts(session, monkeypatch):
    """Gemini's documented shape: the user message becomes content parts
    - text + image_url with a base64 data URL - and ONLY vision
    providers are called (groq has no flag -> dropped)."""
    import buyerintel.llm.router as router_mod

    sent = []

    def fake_post(url, **kwargs):
        sent.append((url, kwargs["json"]))
        return _fake_response("AB12")

    monkeypatch.setattr(router_mod.httpx, "post", fake_post)
    monkeypatch.setattr(router_mod, "get_secret",
                        lambda name, secrets=None: "test-key")
    from buyerintel.llm.router import LLMRouter

    router = LLMRouter(session, config=_cfg())
    out = router.complete_json("read it", schema=TEXT_SCHEMA,
                               task="bulk_extraction",
                               images=[PNG_BYTES])
    assert out == {"text": "AB12"}
    assert len(sent) == 1
    url, payload = sent[0]
    assert "/chat/completions" in url
    user_msg = payload["messages"][-1]
    assert user_msg["role"] == "user"
    assert user_msg["content"][0] == {"type": "text",
                                      "text": pytest.approx(
                                          user_msg["content"][0]["text"])}
    assert "read it" in user_msg["content"][0]["text"]
    assert user_msg["content"][1] == {
        "type": "image_url",
        "image_url": {"url": "data:image/png;base64,"
                             + base64.b64encode(PNG_BYTES).decode()}}
    assert user_msg["content"][0].get("type") == "text"


def test_images_with_no_vision_provider_raises(session, monkeypatch):
    import buyerintel.llm.router as router_mod

    monkeypatch.setattr(router_mod.httpx, "post",
                        lambda *a, **k: _fake_response("x"))
    monkeypatch.setattr(router_mod, "get_secret",
                        lambda name, secrets=None: "test-key")
    from buyerintel.llm.router import LLMError, LLMRouter

    cfg = _cfg()
    cfg["providers"]["gemini"]["enabled"] = False   # no vision provider left
    router = LLMRouter(session, config=cfg)
    with pytest.raises(LLMError, match="vision"):
        router.complete_json("read it", schema=TEXT_SCHEMA,
                             task="bulk_extraction", images=[PNG_BYTES])


def test_images_bypass_the_cache(session, monkeypatch):
    """A captcha image varies per request - a cached answer would replay
    a WRONG token; with images the cache is neither read nor written."""
    import buyerintel.llm.router as router_mod

    calls = []

    def fake_post(url, **kwargs):
        calls.append(url)
        return _fake_response("AB12")

    monkeypatch.setattr(router_mod.httpx, "post", fake_post)
    monkeypatch.setattr(router_mod, "get_secret",
                        lambda name, secrets=None: "test-key")
    from buyerintel.llm.router import LLMRouter

    router = LLMRouter(session, config=_cfg())
    for _ in range(2):
        router.complete_json("read it", schema=TEXT_SCHEMA,
                             task="bulk_extraction", images=[PNG_BYTES])
    assert len(calls) == 2          # no cache hit on the second call


def test_no_images_keeps_the_plain_content(session, monkeypatch):
    """Existing behavior is unchanged: without images the user message
    content stays a plain string."""
    import buyerintel.llm.router as router_mod

    sent = []

    def fake_post(url, **kwargs):
        sent.append(kwargs["json"])
        return _fake_response("ok")

    monkeypatch.setattr(router_mod.httpx, "post", fake_post)
    monkeypatch.setattr(router_mod, "get_secret",
                        lambda name, secrets=None: "test-key")
    from buyerintel.llm.router import LLMRouter

    router = LLMRouter(session, config=_cfg())
    router.complete_json("plain prompt", schema=TEXT_SCHEMA,
                         task="bulk_extraction")
    content = sent[0]["messages"][-1]["content"]
    assert isinstance(content, str) and "plain prompt" in content


# --------------------------------------------- the solver (fake provider)

class FakeRouter:
    def __init__(self, text="AB12"):
        self.text = text
        self.calls = []

    def complete_json(self, prompt, *, schema, task, images=None, **kw):
        self.calls.append({"prompt": prompt, "schema": schema, "task": task,
                           "images": images})
        return {"text": self.text}


def _solver(router, **kwargs):
    from buyerintel.access.solvers.llm_vision import LlmVisionSolver

    params = dict(task="bulk_extraction", min_len=1, max_len=12,
                  charset="alnum")
    params.update(kwargs)
    return LlmVisionSolver(router=router, **params)


# the repo's schema convention is the JSON-schema subset (router.py's
# _check_schema); the spec's schema={'text': str} is shorthand for this
TEXT_SCHEMA = {"type": "object", "required": ["text"],
               "properties": {"text": {"type": "string"}}}


def test_solver_supports_only_generic_image_captcha():
    router = FakeRouter()
    solver = _solver(router)
    assert solver.supports(_challenge()) is True
    # it never attempts image-grid challenges - the OTHER kinds are not its
    for kind in ("recaptcha_v2", "hcaptcha", "cloudflare_turnstile",
                 "consent_wall"):
        assert solver.supports(Challenge(kind=kind, page_url="https://x/")) \
            is False


def test_solver_asks_for_the_characters_only(session):
    router = FakeRouter("AB12")
    solver = _solver(router)
    out = solver.solve(_challenge({"image_b64": base64.b64encode(
        PNG_BYTES).decode()}), ctx=None)
    assert isinstance(out, Solution) and out.value == "AB12"
    assert out.kind == "text" and out.provider == "llm_vision"
    call = router.calls[0]
    assert call["images"] == [PNG_BYTES]      # the DECODED bytes
    assert call["schema"] == {"text": str}
    assert "character" in call["prompt"].lower()


def test_implausible_answers_are_refused(session):
    """Length + charset validation against captcha.llm_vision; an
    implausible answer is never submitted - SolverError (the chain
    records ok=False and the demotion rule sees it)."""
    for bad in ("abc!",                       # charset violation
                "A" * 13,                     # too long (max_len 12)
                ""):                          # empty
        router = FakeRouter(bad)
        with pytest.raises(SolverError):
            _solver(router).solve(_challenge({"image_b64": base64.b64encode(
                PNG_BYTES).decode()}), ctx=None)


def test_min_len_is_enforced(session):
    router = FakeRouter("A")
    with pytest.raises(SolverError, match="length|short"):
        _solver(router, min_len=2).solve(
            _challenge({"image_b64": base64.b64encode(PNG_BYTES).decode()}),
            ctx=None)


def test_missing_image_is_a_solver_error(session):
    router = FakeRouter("AB12")
    with pytest.raises(SolverError, match="image"):
        _solver(router).solve(_challenge({}), ctx=None)


# --------------------------------------------------- THE DEMOTION RULE

def test_the_demotion_rule_takes_a_mostly_wrong_solver_out(session):
    """9.3: 'the result goes to the ledger, so the solver demotes itself
    when it is mostly wrong' - 20 llm_vision solves, all reported_bad
    (section 9.4 marks them after a failed submit) -> the chain SKIPS
    llm_vision (the M10.1.3 ledger's rule, through the M10.4.4 chain)."""
    from buyerintel.access.ledger import mark_reported_bad, record_solve
    from buyerintel.access.solvers.chain import solve

    for _ in range(20):
        row = record_solve(session, "llm_vision", "generic_image_captcha",
                           "old.example", ok=True, now=NOW - timedelta(
                               hours=1))
        mark_reported_bad(session, row.id)
    router = FakeRouter("AB12")
    cfg = {"order": ["llm_vision"], "providers": {
        "llm_vision": {"kind": "llm_vision", "task": "bulk_extraction"}},
        "limits": {}, "llm_vision": {"min_len": 1, "max_len": 12,
                                     "charset": "alnum"}}
    out = solve(session, _challenge({"image_b64": base64.b64encode(
        PNG_BYTES).decode()}), cfg=cfg, now=NOW)
    assert isinstance(out, Unsolved)
    assert out.details["llm_vision"] == "demoted"
    assert router.calls == []          # the solver was never consulted


def test_build_solvers_constructs_llm_vision_with_the_config(session):
    """The chain's registry builds the solver from the provider cfg +
    the captcha.llm_vision bounds."""
    from buyerintel.access.solvers.chain import build_solvers

    cfg = {"order": ["llm_vision"], "providers": {
        "llm_vision": {"kind": "llm_vision", "task": "bulk_extraction"}},
        "limits": {}, "llm_vision": {"min_len": 2, "max_len": 10,
                                     "charset": "digits"}}
    solvers = build_solvers(cfg, session=session)
    solver = solvers["llm_vision"]
    assert solver.name == "llm_vision"
    assert solver.min_len == 2 and solver.max_len == 10
    assert solver.task == "bulk_extraction"
