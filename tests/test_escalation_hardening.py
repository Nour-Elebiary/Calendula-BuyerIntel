"""The escalation-path hardening + the point-3 residue (the owner's
uncapped directive):

- `SearchRouter._escalate` treats a DOWN FlareSolverr as a recorded
  failure (returns None, the router moves on) - never lets
  FlareSolverrError crash a search (the rung5 adapter in
  access/flaresolverr.py has the same semantics; the old
  challenges.py path raised, and the ddddocr install unmasked the
  escape in the sources-seed flow).
- `enrich/challenges._daily_cap_reached`: 0 = UNLIMITED (the ledger's
  convention; the old `count >= 0` made a 0 cap mean "always capped" -
  the opposite of the owner's override).

A7: everything is monkeypatched/offline.
"""

from __future__ import annotations

from buyerintel.enrich import challenges


# ------------------------------------------------------- the cap semantics
def test_daily_cap_zero_means_unlimited(monkeypatch):
    """The owner's override: no self-imposed caps - a cap of 0 is the
    ledger's unlimited, never 'always reached'."""
    monkeypatch.setattr(challenges, "load_yaml", lambda name: {
        "escalation": {"captcha_solver": {"enabled": True, "daily_cap": 0}}})

    def fake_post(url, *, json=None, timeout=None):
        class _R:
            status_code = 200

            def raise_for_status(self):
                return None

            def json(self):
                return {"data": "tok"}

        return _R()

    monkeypatch.setattr(challenges.httpx, "post", fake_post)
    monkeypatch.setattr(challenges, "get_secret", lambda name: "k-test")
    challenges._DAILY_CALLS["count"] = 0
    try:
        assert challenges.solve_captcha("sk", "https://example.com") == "tok"
        assert challenges.solve_captcha("sk", "https://example.com") == "tok"
        assert challenges._DAILY_CALLS["count"] == 2
    finally:
        challenges._DAILY_CALLS["count"] = 0


def test_engines_yaml_daily_cap_is_zero():
    """The config's own cap is OFF (the owner's override 2026-12-04)."""
    from buyerintel.config import load_yaml

    cfg = ((load_yaml("engines.yaml").get("escalation") or {})
           .get("captcha_solver") or {})
    assert cfg.get("daily_cap") == 0


# ------------------------------------------------------ the router's guard
def _router(escalation_enabled: bool = True):
    from buyerintel.search.router import SearchRouter

    return SearchRouter(None, config={
        "engines": {},
        "politeness": {"default_delay_s": 0, "jitter_s": 0},
        "routing": {},
        "escalation": {"flaresolverr": {"enabled": escalation_enabled}},
    })


def test_escalate_records_a_down_flaresolverr_not_a_crash(monkeypatch):
    """FlareSolverr enabled but unreachable -> _escalate returns None
    (a recorded failure the router moves past), never FlareSolverrError
    out of the router."""
    def boom(url):
        raise challenges.FlareSolverrError(
            "flaresolverr unreachable: [WinError 10061] refused")

    monkeypatch.setattr(challenges, "flaresolverr_fetch", boom)
    router = _router(escalation_enabled=True)
    assert router._escalate("q", 5, type("S", (), {"escalations": 0})()) is None


def test_escalate_returns_none_when_disabled():
    from buyerintel.search.router import SearchRouter

    router = SearchRouter(None, config={
        "engines": {}, "politeness": {}, "routing": {},
        "escalation": {"flaresolverr": {"enabled": False}}})
    assert router._escalate("q", 5, type("S", (), {"escalations": 0})()) is None
