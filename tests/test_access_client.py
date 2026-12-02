"""ACCESS CLIENT loop tests (05_M10 section 10.6, task M10.5.1 - tests
BEFORE the code, in access/client.py per section 10's file list, plus
access/memory.py per 10.7).

The whole loop with FAKE rungs (10.6): every outcome class of section
4.2 leads to its listed action; rotation counts stop at `max_rotations`;
a JavaScript shell goes to rung 3 keeping the proxy and profile; a
solved challenge stores cookies and the next request reuses them; the
breaker opens after the configured number of challenges and the next
call raises `Deferred`; a page that fails `accept` is never cached;
`Deferred` becomes a `retry` outcome with the right `run_after`.

A7: no network - every rung is a fake callable; the solver, the proxy
picker and the profile picker are injected fakes; pacing waits are
recorded through an injected sleeper. FlareSolverr's fake server is
M10.5.4 (not here).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from types import SimpleNamespace

import pytest

from buyerintel.access.client import RungResponse
from buyerintel.access.config import (
    AccessConfig,
    BreakerConfig,
    ProxiesConfig,
)
from buyerintel.access.types import AccessError, Deferred, Solution, Unsolved
from buyerintel.timeutil import utcnow

NOW = utcnow() + timedelta(hours=1)
OK_HTML = ("<html><body>" + "shop page content " * 50
           + "</body></html>")              # 900 visible chars > the 500 default
CAPTCHA_URL = "https://www.google.com/sorry/search?q=x"   # detect -> google_sorry
SERP_URL = "https://www.google.com/search?q=x"            # a plain serp URL


@dataclass
class Rung:
    """One fake rung: a log list + the response (or the exception).
    `token_*` is the response it gives on the re-read after a solved
    captcha (the token arrived in ctx)."""

    calls: list = field(default_factory=list)
    html: str = OK_HTML
    status: int = 200
    final_url: str | None = None
    cookies: list = field(default_factory=list)
    error: Exception | None = None
    token_html: str | None = None
    token_final_url: str | None = None
    token_cookies: list | None = None

    def __call__(self, url, ctx):
        self.calls.append({"url": url, "ctx": ctx})
        if self.error is not None:
            raise self.error
        if ctx.token is not None and self.token_html is not None:
            return RungResponse(html=self.token_html, status=200,
                                final_url=self.token_final_url,
                                cookies=list(self.token_cookies or []))
        return RungResponse(html=self.html, status=self.status,
                            final_url=self.final_url,
                            cookies=list(self.cookies))


class FakeContext:
    """The injected proxy/profile picker: one proxy until the client
    excludes it (a rotation), then the next."""

    def __init__(self, proxies, profile=None):
        self.proxies = list(proxies)
        self.profile = profile or {"id": 7, "user_agent": "UA/1"}
        self.calls = []

    def __call__(self, url, host, *, country=None, session_key=None,
                 exclude=(), now=None):
        self.calls.append({"host": host, "country": country,
                           "exclude": tuple(exclude)})
        proxy = next((p for p in self.proxies if p.id not in exclude), None)
        return proxy, self.profile


class FakeReport:
    def __init__(self):
        self.rows = []

    def __call__(self, proxy, host, outcome):
        self.rows.append((proxy.id if proxy else None, host, str(outcome)))


class FakeSolver:
    def __init__(self, answer):
        self.answer = answer
        self.kinds = []

    def __call__(self, session, challenge, *, now=None):
        self.kinds.append(challenge.kind)
        return self.answer


def _proxies(n=4):
    return [SimpleNamespace(id=i + 1,
                            url_hash=f"hash{i}")
            for i in range(n)]


@pytest.fixture(autouse=True)
def _isolated_memory(tmp_path, monkeypatch):
    """10.7's memory file never touches the repo's data/ during the
    tests - the module default is pointed at tmp_path."""
    from buyerintel.access import memory as memory_mod

    monkeypatch.setattr(memory_mod, "DEFAULT_PATH",
                        tmp_path / "memory.json")


def _seed_fk_rows(session):
    """Real Proxy id=1 and FingerprintProfile id=7 rows - the session
    store's FK constraints (the fake picker hands out these ids)."""
    from buyerintel.db.models import FingerprintProfile, Proxy

    session.add(Proxy(id=1, url_hash="hash1", status="active"))
    session.add(FingerprintProfile(id=7, spec={"user_agent": "UA/1"}))
    session.commit()


def _cfg(**kw):
    return AccessConfig(
        max_rotations=kw.pop("max_rotations", 3),
        breaker=kw.pop("breaker", BreakerConfig(challenges=3,
                                                window_minutes=10,
                                                breaker_minutes=60)),
        pacing=kw.pop("pacing", {}),
        **kw)


def _client(session, rungs, *, pick=None, report=None, solver=None,
            config=None, max_rotations=3, sleeper=None, rand=None,
            memory_path=None, **kw):
    from buyerintel.access.client import AccessClient

    if config is None:
        config = _cfg(max_rotations=max_rotations, **kw)
    return AccessClient(
        session, config=config, rungs=rungs,
        pick_context=pick or FakeContext(_proxies()),
        report=report or FakeReport(),
        solver=solver, memory_path=memory_path,
        sleeper=sleeper, rand=rand)


def _access_attempts(session):
    from buyerintel.db.models import AccessAttempt

    return session.query(AccessAttempt).order_by(AccessAttempt.id).all()


# ------------------------------------------------------------ the basics

def test_ok_returns_the_first_result_and_does_not_escalate(session):
    rung1 = Rung()
    client = _client(session, {1: rung1})
    out = client.get("https://shop.example/", purpose="page")
    assert out.rung == 1 and len(out.html) > 0
    assert out.from_cache is False and out.status == 200
    assert len(rung1.calls) == 1
    assert [a.rung for a in out.attempts] == [1]
    assert out.attempts[0].outcome == "ok"
    # 10.8: the attempt is also stored in the access_attempt table
    rows = _access_attempts(session)
    assert len(rows) == 1 and rows[0].outcome == "ok" and rows[0].rung == 1


def test_cached_page_is_returned_without_rung_calls(session):
    rung1 = Rung()
    client = _client(session, {1: rung1})
    first = client.get("https://shop.example/", purpose="page")
    second = client.get("https://shop.example/", purpose="page")
    assert len(rung1.calls) == 1          # the second call was served
    assert second.from_cache is True and second.html == first.html


def test_not_found_stops_immediately(session):
    rung1 = Rung(status=404)
    rung2 = Rung()
    client = _client(session, {1: rung1, 2: rung2})
    with pytest.raises(AccessError) as exc:
        client.get("https://shop.example/missing", purpose="page")
    assert exc.value.outcome_class == "not_found"
    assert len(rung2.calls) == 0          # permanent - no rung can fix it


# ------------------------------------- every outcome class's listed action

def test_network_retries_the_same_rung_then_escalates(session):
    rung1 = Rung(error=ConnectionError("dns"))
    rung2 = Rung()
    pick = FakeContext(_proxies())
    client = _client(session, {1: rung1, 2: rung2}, pick=pick)
    out = client.get("https://shop.example/", purpose="page")
    assert out.rung == 2
    # retry once on the same rung with a DIFFERENT proxy, then escalate
    assert [a.outcome for a in out.attempts] == ["network", "network", "ok"]
    assert pick.calls[1]["exclude"] == (1,)   # the retry rotated the proxy


def test_rate_limited_rotates_then_defers_on_cooldown(session):
    rung1 = Rung(status=429, html="blocked")
    client = _client(session, {1: rung1}, max_rotations=2)
    with pytest.raises(Deferred) as exc:
        client.get("https://shop.example/", purpose="page")
    assert "rate_limited" in exc.value.reason
    # rotation counts stop at max_rotations: 2 rotations + the first try
    assert len(rung1.calls) == 3
    assert len({c["ctx"].proxy_id for c in rung1.calls}) == 3


def test_geo_block_retries_for_the_country(session):
    rung1 = Rung(status=451, html="unavailable")
    rung2 = Rung()
    pick = FakeContext(_proxies())
    client = _client(session, {1: rung1, 2: rung2}, pick=pick)
    out = client.get("https://shop.example/", purpose="page", country="DE")
    assert out.rung == 2
    assert all(c["country"] == "DE" for c in pick.calls)


def test_js_shell_goes_to_rung_3_keeping_proxy_and_profile(session):
    shell = Rung(html="<html><body>hi</body></html>")      # 2 visible chars
    browser = Rung()
    pick = FakeContext(_proxies())
    client = _client(session, {1: shell, 3: browser}, pick=pick,
                     config=_cfg(min_visible_chars=100))
    out = client.get("https://shop.example/", purpose="page")
    assert out.rung == 3
    assert [a.outcome for a in out.attempts] == ["js_shell", "ok"]
    # SAME proxy and profile - no rotation on a js shell
    assert out.attempts[0].proxy_id == out.attempts[1].proxy_id == 1
    assert out.attempts[0].profile_id == out.attempts[1].profile_id == 7


def test_consent_wall_goes_to_rung_3_with_the_accept_action(session, ):
    _seed_fk_rows(session)
    consent = Rung(html="<html><body><form>Accept all</form></body></html>")
    browser = Rung(cookies=[{"name": "CONSENT", "value": "yes"}])
    client = _client(session, {1: consent, 3: browser})
    out = client.get("https://shop.example/", purpose="page")
    assert out.rung == 3
    assert out.attempts[0].outcome == "consent_wall"
    ctx = browser.calls[0]["ctx"]
    assert "accept_consent" in (ctx.actions or [])
    # the consent session is persisted so it is not shown again (8.4)
    from buyerintel.db.models import SessionState

    assert session.query(SessionState).count() == 1


def test_challenge_cloudflare_climbs_to_flaresolverr(session):
    cf = Rung(html="<html><head><title>Just a moment...</title></head>"
                   "<body>cf-chl</body></html>", status=403)
    flaresolverr = Rung()
    client = _client(session, {1: Rung(html=cf.html, status=403),
                               3: Rung(html=cf.html, status=403),
                               5: flaresolverr})
    out = client.get("https://shop.example/", purpose="page")
    assert out.rung == 5
    assert [a.outcome for a in out.attempts] == [
        "challenge_cloudflare", "challenge_cloudflare", "ok"]


def test_challenge_captcha_solves_and_stores_cookies(session):
    _seed_fk_rows(session)
    page = Rung(html="sorry", status=200,     # the challenge...
                token_html=OK_HTML,           # ...the re-read after the token
                token_final_url="https://shop.example/",
                token_cookies=[{"name": "clearance", "value": "c"}])
    solver = FakeSolver(Solution(kind="token", value="TOK",
                                 provider="fake"))
    client = _client(session, {1: page}, solver=solver)
    out = client.get(CAPTCHA_URL, purpose="serp")
    assert out.rung == 1 and out.attempts[-1].outcome == "ok"
    assert out.attempts[0].outcome == "challenge_captcha"
    assert out.attempts[0].solver == "fake"
    assert solver.kinds == ["google_sorry"]
    # the token was handed to the re-read rung for injection (rung 6 path)
    assert page.calls[1]["ctx"].token == "TOK"
    # the solved challenge's cookies are stored (8.4) ...
    from buyerintel.db.models import SessionState

    row = session.query(SessionState).one()
    assert row.cookies == [{"name": "clearance", "value": "c"}]
    # ... and the NEXT request reuses them (8.4: same host, profile,
    # proxy and user agent)
    pick = FakeContext(_proxies(), profile={"id": 7, "user_agent": "UA/1"})
    rung = Rung()
    client2 = _client(session, {1: rung}, pick=pick,
                      solver=FakeSolver(Unsolved("nope")))
    out2 = client2.get(SERP_URL, purpose="serp")
    assert client2._load_cookies(1, 7, "UA/1") == [
        {"name": "clearance", "value": "c"}]
    assert rung.calls[0]["ctx"].cookies == [
        {"name": "clearance", "value": "c"}]
    assert out2.rung == 1


def test_challenge_unknown_rotates_to_headed_rung3_then_rung4(session):
    """The unknown-block path needs several rotations before rung 4 -
    the breaker is raised here (challenges=10) so the flow completes;
    the 3-challenge threshold is pinned by the breaker test."""
    blocked = Rung(status=503, html="blocked")
    browser = Rung(html=blocked.html, status=503)
    rung4 = Rung()
    client = _client(session, {1: Rung(html=blocked.html, status=503),
                               3: browser,
                               4: rung4},
                     config=_cfg(breaker=BreakerConfig(challenges=10,
                                                       window_minutes=10,
                                                       breaker_minutes=60)))
    out = client.get("https://shop.example/", purpose="page")
    assert out.rung == 4
    # the browser rung is tried HEADED (headless: false)
    assert browser.calls[0]["ctx"].headless is False


def test_hard_block_rotates_up_to_max_rotations_then_stops(session):
    rung1 = Rung(status=403, html="refused")
    client = _client(session, {1: rung1}, max_rotations=2)
    with pytest.raises(AccessError) as exc:
        client.get("https://shop.example/", purpose="page")
    assert exc.value.outcome_class == "hard_block"
    assert len(rung1.calls) == 3          # the try + 2 rotations
    assert len(exc.value.attempts) == 3


def test_a_rung_raises_network_when_it_errors(session):
    """A rung that RAISES (a real rung's BlockedError / an httpx error)
    is a `network` outcome: retry once, then escalate (10.2's decision
    table)."""
    rung1 = Rung(error=RuntimeError("boom"))
    client = _client(session, {1: rung1}, max_rotations=1)
    with pytest.raises(AccessError) as exc:
        client.get("https://shop.example/", purpose="page")
    assert exc.value.outcome_class == "network"
    assert all(a.outcome == "network" for a in exc.value.attempts)


# ------------------------------------------------------------- the breaker

def test_breaker_opens_after_configured_challenges(session):
    blocked = Rung(html="sorry", status=200)   # the /sorry URL: a captcha
    solver = FakeSolver(Unsolved("nope"))
    client = _client(session, {1: blocked}, solver=solver)
    for _ in range(3):                     # breaker.challenges = 3
        with pytest.raises(AccessError):
            client.get(CAPTCHA_URL, purpose="serp")
    calls_after_three = len(blocked.calls)
    # the next call raises Deferred BEFORE any rung runs
    with pytest.raises(Deferred) as exc:
        client.get(CAPTCHA_URL, purpose="serp")
    assert "breaker" in exc.value.reason
    assert len(blocked.calls) == calls_after_three
    assert exc.value.until > NOW


def test_deferred_becomes_a_retry_outcome_with_the_right_run_after(session):
    """10.6: 'Deferred becomes a retry outcome with the right
    run_after' - through the M10.0.5 helper."""
    from buyerintel.pipeline.jobs._defer import deferred_outcome
    from buyerintel.pipeline.worker import JobOutcome

    until = NOW + timedelta(minutes=60)
    outcome = deferred_outcome(Deferred(until, "breaker open"))
    assert isinstance(outcome, JobOutcome)
    assert outcome.status == "retry" and outcome.run_after == until
    assert outcome.result["deferred"] is True


# --------------------------------------------------------- cache rules

def test_a_page_that_fails_accept_is_never_cached(session):
    ok = Rung()
    client = _client(session, {1: ok}, max_rotations=1)
    with pytest.raises(AccessError) as exc:
        client.get("https://shop.example/", purpose="page",
                   accept=lambda html: False)
    assert exc.value.outcome_class == "accept_failed"
    assert len(ok.calls) == 2             # try + rotation, nothing cached
    # a THIRD get re-runs the rung - the failed page was never cached
    client2 = _client(session, {1: ok}, max_rotations=1)
    out = client2.get("https://shop.example/", purpose="page",
                      accept=lambda html: True)
    assert len(ok.calls) == 3 and out.rung == 1


# -------------------------------------------------------------- pacing

def test_pacing_waits_on_the_same_bucket_only(session):
    waits = []
    rung1 = Rung()
    cfg = _cfg(pacing={"default": [2, 4]})
    # (exit 1, shop.example) twice -> one wait; (exit 2, other host) -> none
    client = _client(session, {1: rung1}, pick=FakeContext(_proxies(1)),
                     sleeper=waits.append, rand=lambda a, b: a,
                     config=cfg)
    client.get("https://shop.example/", purpose="page")
    client.get("https://shop.example/other", purpose="page")
    assert len(waits) == 1 and 0 <= waits[0] <= 2
    # a different exit + host class starts a NEW bucket (no wait)
    client2 = _client(session, {1: Rung()}, pick=FakeContext(_proxies(1)),
                      sleeper=waits.append, rand=lambda a, b: a,
                      config=cfg)
    client2.get("https://other.example/", purpose="page")
    assert len(waits) == 1                # no wait for a fresh bucket


# ------------------------------------------------------ per-host memory

def test_memory_starts_at_the_last_rung_that_worked(session, tmp_path):
    path = tmp_path / "memory.json"
    rung1 = Rung(error=ConnectionError("dns"))
    rung2 = Rung()
    client = _client(session, {1: rung1, 2: rung2}, memory_path=path)
    out = client.get("https://shop.example/", purpose="page")
    assert out.rung == 2
    from buyerintel.access.memory import load_memory

    stored = load_memory(path)
    assert stored["shop.example"]["rung"] == 2
    # a FRESH client (a fresh memory object, same file) starts at rung 2
    rung1b = Rung()
    rung2b = Rung()
    client2 = _client(session, {1: rung1b, 2: rung2b}, memory_path=path)
    out2 = client2.get("https://shop.example/", purpose="page")
    assert out2.rung == 2
    assert len(rung1b.calls) == 0         # rung 1 was never tried


def test_memory_forgets_after_seven_days(session, tmp_path):
    path = tmp_path / "memory.json"
    from buyerintel.access.memory import record_success

    record_success("shop.example", 5, now=NOW - timedelta(days=8),
                   path=path)
    rung1 = Rung()
    client = _client(session, {1: rung1}, memory_path=path)
    out = client.get("https://shop.example/", purpose="page")
    assert out.rung == 1                  # older than 7 days -> rung 1


def test_hard_serp_hosts_start_at_rung_3(session):
    """10.2 step 4: 'else rung 3 for serp and maps purposes on hosts
    configured as hard' - the per_host-listed hosts (google.com et al,
    the config's hard hosts)."""
    cfg = _cfg(proxies=ProxiesConfig(per_host={
        "www.google.com": "direct_then_pool"}))
    rung3 = Rung()
    client = _client(session, {3: rung3}, config=cfg)
    out = client.get(SERP_URL, purpose="serp")
    assert out.rung == 3                  # never tried rung 1


def test_unsolved_captcha_with_a_retry_at_defers(session):
    blocked = Rung(html="sorry", status=200)
    solver = FakeSolver(Unsolved("quota", retry_at=NOW + timedelta(hours=2)))
    client = _client(session, {1: blocked}, solver=solver)
    with pytest.raises(Deferred) as exc:
        client.get(CAPTCHA_URL, purpose="serp")
    assert exc.value.until == solver.answer.retry_at
    assert "unsolved" in exc.value.reason
