"""SOLVER CHAIN tests (05_M10 section 9.2, task M10.4.4 - tests BEFORE
the code, in access/solvers/chain.py per the spec).

`solve(session, challenge, *, cfg, ctx=None, now=None, solvers=None)`
walks `captcha.order`. A solver is SKIPPED, with the reason recorded,
when: it has no key (`no_key`), it does not support the kind
(`unsupported`), its quota is used (`quota`), or it is demoted
(`demoted`). A `SolverError` moves to the next solver. Every CALL
(skips are not calls) writes a `captcha_solve` row through the ledger
(M10.1.3's record_solve). If nothing solves, the chain returns
`Unsolved(reason, retry_at)` - retry_at = the EARLIEST quota reset among
the quota skips (the soonest a provider frees up); None otherwise.

The chain never talks HTTP itself; the solvers do (test doubles here;
NopeCHA's adapter tests run against a fake LOCAL server). A7: no
network.
"""
from __future__ import annotations

from datetime import timedelta

from buyerintel.access.types import (
    Challenge,
    QuotaExhausted,
    Solution,
    SolverError,
    Unsolved,
)
from buyerintel.db.models import CaptchaSolve
from buyerintel.timeutil import utcnow

NOW = utcnow() + timedelta(hours=1)


class FakeSolver:
    def __init__(self, name, *, supported=True, solution="TOKEN",
                 error=None, raise_quota=None, returns_none=False):
        self.name = name
        self._supported = supported
        self._solution = solution
        self._error = error
        self._raise_quota = raise_quota
        self._returns_none = returns_none
        self.solve_calls = 0

    def supports(self, challenge) -> bool:
        return self._supported

    def solve(self, challenge, ctx):
        self.solve_calls += 1
        if self._error:
            raise SolverError(self._error)
        if self._raise_quota:
            raise QuotaExhausted(self._raise_quota, 1, 1, NOW)
        if self._returns_none:
            return None
        return Solution(kind="token", value=self._solution,
                        provider=self.name, task_id=None, ms=5)


def _challenge(kind="hcaptcha"):
    return Challenge(kind=kind, page_url="https://shop.example/login",
                     sitekey="SITE-KEY")


def _cfg(order, providers=None, limits=None):
    return {"order": order, "providers": providers or {}, "limits": limits or {}}


def _rows(session):
    return session.query(CaptchaSolve).order_by(CaptchaSolve.id).all()


# ------------------------------------------------------------ the happy path

def test_chain_returns_the_first_solution_in_order(session):
    from buyerintel.access.solvers.chain import solve

    a = FakeSolver("a", solution="TOK-A")
    b = FakeSolver("b", solution="TOK-B")
    out = solve(session, _challenge(), cfg=_cfg(["a", "b"]),
                solvers={"a": a, "b": b}, now=NOW)
    assert isinstance(out, Solution) and out.value == "TOK-A"
    assert out.provider == "a" and b.solve_calls == 0
    rows = _rows(session)          # EVERY call writes a ledger row
    assert len(rows) == 1 and rows[0].provider == "a" and rows[0].ok


# ---------------------------------------------------------------- skips

def test_no_key_skip(session, monkeypatch):
    from buyerintel.access.solvers import chain as chain_mod
    from buyerintel.access.solvers.chain import solve

    a = FakeSolver("a")
    b = FakeSolver("b", solution="TOK-B")
    cfg = _cfg(["a", "b"], providers={
        "a": {"key_secret": "a_api_key"}, "b": {"key_secret": "b_api_key"}})

    # the chain binds get_secret into its own namespace at import time -
    # patch THAT reference (config_mod.get_secret would miss it)
    def fake_secret(name, secrets=None):
        return "KEY-B" if name == "b_api_key" else None
    monkeypatch.setattr(chain_mod, "get_secret", fake_secret)

    out = solve(session, _challenge(), cfg=cfg, solvers={"a": a, "b": b},
                now=NOW)
    assert isinstance(out, Solution) and out.provider == "b"
    assert a.solve_calls == 0          # skipped before any call
    assert len(_rows(session)) == 1    # only b's call is on the ledger


def test_unsupported_skip(session):
    from buyerintel.access.solvers.chain import solve

    a = FakeSolver("a", supported=False)
    b = FakeSolver("b", solution="TOK-B")
    out = solve(session, _challenge(), cfg=_cfg(["a", "b"]),
                solvers={"a": a, "b": b}, now=NOW)
    assert out.provider == "b" and a.solve_calls == 0


def test_quota_skip_from_the_ledger(session):
    """Provider a's own cap (quota_per_day=1 over the 23h rolling window)
    is spent -> QuotaExhausted -> skip; b solves."""
    from buyerintel.access.ledger import record_solve
    from buyerintel.access.solvers.chain import solve

    record_solve(session, "a", "hcaptcha", "shop.example", ok=True, now=NOW)
    a = FakeSolver("a")
    b = FakeSolver("b", solution="TOK-B")
    cfg = _cfg(["a", "b"], providers={
        "a": {"quota_per_day": 1, "rolling_window_hours": 23},
        "b": {"quota_per_day": 0}})
    out = solve(session, _challenge(), cfg=cfg, solvers={"a": a, "b": b},
                now=NOW)
    assert out.provider == "b" and a.solve_calls == 0


def test_global_daily_quota_skips_everyone_and_sets_retry_at(session):
    """The global daily cap (limits.daily_solves) skips EVERY provider:
    Unsolved with retry_at = the next UTC day start."""
    from buyerintel.access.ledger import record_solve
    from buyerintel.access.solvers.chain import solve

    record_solve(session, "zzz", "hcaptcha", "shop.example", ok=True,
                 now=NOW)
    a, b = FakeSolver("a"), FakeSolver("b")
    cfg = _cfg(["a", "b"], limits={"daily_solves": 1})
    out = solve(session, _challenge(), cfg=cfg, solvers={"a": a, "b": b},
                now=NOW)
    assert isinstance(out, Unsolved)
    assert a.solve_calls == 0 and b.solve_calls == 0
    assert out.retry_at == NOW.replace(hour=0, minute=0, second=0,
                                       microsecond=0) + timedelta(days=1)


def test_demoted_skip(session):
    """A provider whose LAST 20 solves were all reported_bad is demoted
    (the M10.1.3 rule) -> skip; b solves."""
    from buyerintel.access.ledger import record_solve
    from buyerintel.access.solvers.chain import solve

    for _i in range(20):
        row = record_solve(session, "a", "hcaptcha", "shop.example",
                           ok=True, now=NOW - timedelta(hours=1))
        row.reported_bad = True
    session.commit()
    a, b = FakeSolver("a"), FakeSolver("b", solution="TOK-B")
    out = solve(session, _challenge(), cfg=_cfg(["a", "b"]),
                solvers={"a": a, "b": b}, now=NOW)
    assert out.provider == "b" and a.solve_calls == 0


# ------------------------------------------------------- errors and failure

def test_solver_error_then_next(session):
    from buyerintel.access.solvers.chain import solve

    a = FakeSolver("a", error="boom")
    b = FakeSolver("b", solution="TOK-B")
    out = solve(session, _challenge(), cfg=_cfg(["a", "b"]),
                solvers={"a": a, "b": b}, now=NOW)
    assert isinstance(out, Solution) and out.provider == "b"
    rows = _rows(session)
    assert len(rows) == 2
    assert rows[0].provider == "a" and not rows[0].ok
    assert "boom" in (rows[0].error or "")
    assert rows[1].provider == "b" and rows[1].ok


def test_all_failed_returns_unsolved(session):
    from buyerintel.access.solvers.chain import solve

    a = FakeSolver("a", error="e1")
    b = FakeSolver("b", error="e2")
    out = solve(session, _challenge(), cfg=_cfg(["a", "b"]),
                solvers={"a": a, "b": b}, now=NOW)
    assert isinstance(out, Unsolved)
    assert "a" in out.reason and "b" in out.reason
    assert out.retry_at is None        # no quota signal -> no retry time
    assert len(_rows(session)) == 2    # both failed calls on the ledger


def test_a_none_solution_moves_on(session):
    from buyerintel.access.solvers.chain import solve

    a = FakeSolver("a", returns_none=True)
    b = FakeSolver("b", solution="TOK-B")
    out = solve(session, _challenge(), cfg=_cfg(["a", "b"]),
                solvers={"a": a, "b": b}, now=NOW)
    assert out.provider == "b"
    assert not _rows(session)[0].ok


def test_empty_order_is_unsolved(session):
    from buyerintel.access.solvers.chain import solve

    out = solve(session, _challenge(), cfg=_cfg([]), now=NOW)
    assert isinstance(out, Unsolved)
    assert _rows(session) == []
