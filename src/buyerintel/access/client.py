"""access/client.py - the fetch-ladder v2 client (05_M10 section 10,
task M10.5.1): the loop of section 10.2 with the decision table of
section 4.2 as its heart.

`AccessClient.get(url, ...)`:

1. **Cache.** A cached page is returned when the caller allows it
   (the caller's `accept`, when given, must pass a cached page too).
   A page that carries a challenge, fails `accept` or is a JavaScript
   shell is NEVER cached - only an `ok` outcome reaches the cache
   (9.1: detection runs on every response before any store).
2. **Breaker and pacing.** The circuit breaker is per (exit, host):
   `breaker.challenges` blocking challenges within `window_minutes`
   open it for `breaker_minutes`; `Deferred` is raised until then.
   Otherwise every attempt waits on the (exit, host class) token
   bucket from access.yaml's `pacing` table (S4) - [min, max] seconds
   between attempts, jittered.
3. **Context.** Proxy and profile by the injected picker (the real
   one is selection.ProxySelector, 7.3, with session_key stickiness
   and 8.3's pool); stored session cookies by 8.4.
4. **Start rung.** The last rung that worked for this host within 7
   days (access/memory.py, persisted to data/access_memory.json),
   else rung 1; rung 3 for `serp`/`maps` purposes on hosts configured
   as hard (the proxies.per_host-listed hosts).
5. **Attempt.** The rung callable returns a RungResponse; the outcome
   class is built from the status, detect(...), `min_visible_chars`
   and `accept` (the recognition column of section 4.2); the attempt
   is recorded (4.3 + the access_attempt table, 10.8) and the proxy
   gets its 7.4 feedback.
6. **Decide** with section 4.2's table; after a solved challenge
   (captcha or consent) the session cookies are stored (8.4).
7. **End.** The first `ok` result is returned. Every route exhausted
   raises `AccessError` with the class of the last outcome - or
   `Deferred` when the cause is quota (a solver's retry_at), the
   cooldown, or an open breaker. Failures are never silent: the
   attempts travel on the result and the error.

The rungs are INJECTED (`rungs={1: fn, ...}`) - the real rungs of
section 10.3 are tasks M10.5.2/M10.5.3; a rung number not in the dict
is unavailable and the loop skips it (a technical skip). A rung that
RAISES is a `network` outcome (retry once on the same rung with a
different proxy, then escalate one rung). The loop is bounded by a
per-URL attempt cap so it always terminates.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from random import uniform
from urllib.parse import urlsplit

from buyerintel.access import memory
from buyerintel.access.types import (
    AccessError,
    Attempt,
    Challenge,
    Deferred,
    OutcomeClass,
    OutcomeLike,
    Solution,
    Unsolved,
)
from buyerintel.enrich.fetch import (
    FetchResult,
    _cache_get,
    _cache_put,
    _visible_chars,
)
from buyerintel.timeutil import utcnow

log = logging.getLogger(__name__)

MAX_RUNG = 6
LOOP_GUARD = 32          # per-URL attempt cap: the loop always terminates

# the outcomes that count for the breaker (any blocking challenge)
_CHALLENGE_OUTCOMES = frozenset({
    OutcomeClass.CHALLENGE_CLOUDFLARE, OutcomeClass.CHALLENGE_CAPTCHA,
    OutcomeClass.CHALLENGE_UNKNOWN,
})

DEFAULT_BREAKER_PATH = "data/access_breaker.json"


def load_breaker_state(path=None) -> dict:
    """The persisted OPEN breakers ({'<exit>|<host>': iso-open-until});
    expired entries are dropped. An absent or corrupt file is an empty
    state, never a crash."""
    import pathlib

    file = pathlib.Path(path or DEFAULT_BREAKER_PATH)
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    now = utcnow()
    out: dict = {}
    for key, until in data.items():
        try:
            parsed = datetime.fromisoformat(str(until))
        except ValueError:
            continue
        if parsed > now:
            out[str(key)] = str(until)
    return out


def save_breaker_state(state: dict, path=None) -> None:
    """Persist the open breakers (best-effort: a failed write is
    logged, never raised)."""
    import pathlib

    file = pathlib.Path(path or DEFAULT_BREAKER_PATH)
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes((json.dumps(state, indent=1, sort_keys=True)
                          + "\n").encode("utf-8"))
    except OSError as exc:
        log.warning("breaker state not written (%s): %s", file, exc)


@dataclass
class RungResponse:
    """What one rung call answers (the raw material of 10.2 step 5).
    The real rungs of M10.5.2 build this from their transports; the
    tests' fake rungs construct it directly."""

    html: str = ""
    status: int | None = 200
    headers: dict = field(default_factory=dict)
    final_url: str | None = None
    cookies: list = field(default_factory=list)
    # M10.5.2: the page-action pipeline's notes (what the stages did) -
    # additive, the M10.5.1 loop ignores them
    notes: list = field(default_factory=list)
    # M10.5.4: rung 5's FlareSolverr returns the USER AGENT the page
    # was fetched with (the clearance cookie is bound to it, 10.4) -
    # the earning UA the session store keeps for that (host, profile,
    # proxy). None = the rung's own/none (the profile's is used).
    user_agent: str | None = None


@dataclass
class RungContext:
    """What one rung call gets: the picked proxy/profile (ids for the
    records; the raw URL only inside the transport - never logged, rule
    A3), the stored session cookies (8.4), the named page actions, the
    browser flags, and a solved token to inject (the rung-6 path)."""

    proxy_url: str | None = None
    proxy_id: int | None = None
    profile: dict | None = None
    cookies: list | None = None
    actions: list | None = None
    solve_cloudflare: bool = False
    headless: bool | str = True
    token: str | None = None


def _kind_to_outcome(challenge: Challenge) -> OutcomeClass:
    """4.2's recognition column: a detected challenge kind -> its
    outcome class (rate_limit_page is the 'too many requests' class;
    google_sorry and the widget kinds are the captcha class)."""
    if challenge.kind == "consent_wall":
        return OutcomeClass.CONSENT_WALL
    if challenge.kind == "cloudflare_interstitial":
        return OutcomeClass.CHALLENGE_CLOUDFLARE
    if challenge.kind == "rate_limit_page":
        return OutcomeClass.RATE_LIMITED
    if challenge.kind == "challenge_unknown":
        return OutcomeClass.CHALLENGE_UNKNOWN
    return OutcomeClass.CHALLENGE_CAPTCHA


class AccessClient:
    """The section 10.2 loop over injected rungs; the decision table of
    section 4.2 picks every next action, nothing is improvised."""

    def __init__(self, session, config=None, *, rungs=None,
                 pick_context=None, report=None, solver=None,
                 memory_path=None, sleeper=None, rand=None,
                 breaker_path=None, pacing_path=None):
        self.session = session
        self.config = config
        self.rungs = dict(rungs or {})
        self._pick_context = pick_context
        self._report = report
        self._solver = solver
        self.memory_path = memory_path
        self._sleep = sleeper if sleeper is not None else time.sleep
        self._rand = rand if rand is not None else uniform
        # the breaker: per (exit, host) challenge timestamps + open state
        self._breaker_hits: dict[tuple, list] = {}
        self._breaker_open: dict[tuple, object] = {}
        # the breaker's OPEN state persisted across client instances (the
        # client is built per fetch - and across processes, so the UI's
        # Access tab sees the worker's opens, M10.9.2). Only when a path
        # is given (the production fetch passes one; unit tests don't).
        self.breaker_path = breaker_path
        # the adaptive pacing (17.5, M10.A.7): the per-pair multiplier
        # over the table's [min, max] jitter, persisted when a path is
        # given (the production fetch passes data/pacing_state.json;
        # unit tests don't - the multiplier is 1.0, the old behavior)
        from buyerintel.access.pacing import Pacer

        self._pacer = Pacer(
            self.config.pacing if self.config else {},
            state_path=pacing_path)
        if breaker_path is not None:
            for key, until in load_breaker_state(breaker_path).items():
                exit_s, _, host_s = key.partition("|")
                try:
                    exit_key: object = int(exit_s)
                except ValueError:
                    exit_key = exit_s
                try:
                    parsed = datetime.fromisoformat(until)
                except ValueError:
                    continue
                if parsed > utcnow():
                    self._breaker_open[(exit_key, host_s)] = parsed
        # the token buckets: (exit, host class) -> last attempt (monotonic)
        self._buckets: dict[tuple, float] = {}
        self._host = ""          # set per get() (the cookie store's key)

    # ------------------------------------------------------------- get

    def get(self, url: str, *, min_visible_chars: int | None = None,
            purpose: str | None = None, session_key: str | None = None,
            country: str | None = None, host_class: str | None = None,
            actions: list | None = None,
            accept=None) -> FetchResult:
        """One fetch through the loop (10.2)."""
        host = urlsplit(url).hostname or url
        bucket_class = host_class or host
        self._host = host
        attempts: list[Attempt] = []

        cfg = self.config
        # 10.1: the argument's default comes from access.yaml
        if min_visible_chars is None and cfg is not None:
            min_visible_chars = cfg.min_visible_chars

        # 1 cache ------------------------------------------------------
        cached = _cache_get(self.session, url)
        if cached is not None and (accept is None or accept(cached.html)):
            return cached

        # 4 start rung ---------------------------------------------------
        hard = bool(cfg and host in (cfg.proxies.per_host or {}))
        rung = memory.start_rung(host, now=utcnow(), purpose=purpose,
                                 hard=hard, path=self.memory_path) or 1
        max_rot = cfg.max_rotations if cfg else 3

        rotations = 0
        exclude: tuple = ()
        retried_network = False
        solved_challenge = False
        headed = False
        token: str | None = None
        tried_flare = False
        last_outcome: OutcomeLike = OutcomeClass.NETWORK

        while len(attempts) < LOOP_GUARD and rung <= MAX_RUNG:
            if rung not in self.rungs:
                # 10.2 step 4: an unavailable rung is a technical skip -
                # the loop advances (its reason lands in the next note)
                rung += 1
                continue
            fn = self.rungs[rung]

            # 3 pick the context (a pure lookup - no request is made
            # before the breaker and pacing checks below) ---------------
            proxy = profile = None
            now = utcnow()
            if self._pick_context is not None:
                proxy, profile = self._pick_context(
                    url, host, country=country, session_key=session_key,
                    exclude=exclude, now=now)
            exit_key = proxy.id if proxy is not None else "direct"

            # 2 breaker, then pacing (10.2's order) ---------------------
            breaker_key = (exit_key, host)
            self._breaker_check(breaker_key, now)
            self._pace(bucket_class, exit_key)

            ctx = RungContext(
                proxy_id=proxy.id if proxy is not None else None,
                profile=profile,
                cookies=self._load_cookies(
                    proxy.id if proxy is not None else None,
                    (profile or {}).get("id"),
                    (profile or {}).get("user_agent") or ""),
                actions=list(actions) if actions else None,
                solve_cloudflare=(rung == 3
                                  and bool(cfg.browser.solve_cloudflare)
                                  if cfg else rung == 3),
                headless=False if headed else (
                    cfg.browser.headless if cfg else True),
                token=token)

            # 5 attempt -------------------------------------------------
            started = time.monotonic()
            try:
                resp = fn(url, ctx)
            except Exception as exc:   # noqa: BLE001 - a raising rung is
                resp = RungResponse()  # a network outcome (10.2 step 5)
                challenge = None
                outcome: OutcomeLike = OutcomeClass.NETWORK
                note = f"{type(exc).__name__}: {exc}"[:200]
            else:
                outcome, note, challenge = self._classify(
                    url, resp, min_visible_chars=min_visible_chars,
                    accept=accept)
            attempt = Attempt(
                rung=rung, outcome=outcome,
                proxy_id=ctx.proxy_id, profile_id=(profile or {}).get("id"),
                http_status=resp.status,
                ms=int((time.monotonic() - started) * 1000),
                bytes=len(resp.html.encode("utf-8", "ignore")),
                challenge=challenge.kind if challenge is not None else None,
                note=note)
            attempts.append(attempt)
            self._record_attempt(attempt, host, bucket_class)
            if proxy is not None and self._report is not None:
                self._report(proxy, host, str(outcome))
            if outcome in _CHALLENGE_OUTCOMES:
                self._breaker_hit(breaker_key, utcnow())
            # the adaptive pacing (17.5, M10.A.7): the outcome teaches
            # the pair's delay (challenges/rate-limits lengthen, oks
            # shorten back; the persisted multiplier rides _pace)
            if outcome == OutcomeClass.OK:
                self._pacer.record_outcome(exit_key, bucket_class, "ok")
            elif outcome == OutcomeClass.RATE_LIMITED:
                self._pacer.record_outcome(exit_key, bucket_class,
                                           "rate_limited")
            elif outcome in _CHALLENGE_OUTCOMES:
                self._pacer.record_outcome(exit_key, bucket_class,
                                           "challenge")

            # 6 decide (section 4.2's table) -----------------------------
            if outcome == OutcomeClass.OK:
                memory.record_success(host, rung, now=utcnow(),
                                      path=self.memory_path)
                if solved_challenge:
                    self._store_cookies(profile, proxy, host, resp)
                result = FetchResult(
                    url=url, html=resp.html, rung=rung,
                    attempts=list(attempts),      # 4.3: the Attempt objects
                    status=resp.status, final_url=resp.final_url,
                    cookies=list(resp.cookies))
                _cache_put(self.session, result)
                return result
            last_outcome = outcome

            if outcome == OutcomeClass.NOT_FOUND:
                break                        # permanent; no rung can fix it
            if outcome == OutcomeClass.JS_SHELL:
                rung = 3                     # browser rung, same context
                continue
            if outcome == OutcomeClass.CONSENT_WALL:
                rung = 3
                actions = list(actions or []) + ["accept_consent"]
                solved_challenge = True      # the session persists (8.4)
                continue
            if outcome == OutcomeClass.CHALLENGE_CLOUDFLARE:
                if rung < 3:
                    rung = 3                 # browser + solve_cloudflare
                    continue
                if 5 in self.rungs and not tried_flare:
                    tried_flare = True
                    solved_challenge = True   # FlareSolverr solved it -
                    rung = 5                 # 10.4: its cookies+UA store
                    continue
                break
            if outcome == OutcomeClass.CHALLENGE_CAPTCHA:
                answer = self._solve(challenge, now=utcnow())
                if isinstance(answer, Solution):
                    token = (answer.value if isinstance(answer.value, str)
                             else json.dumps(answer.value))
                    attempt.solver = answer.provider
                    solved_challenge = True
                    continue                 # re-read, injecting the token
                if isinstance(answer, Unsolved) and answer.retry_at:
                    # the cause is quota -> Deferred (10.2 step 7)
                    raise Deferred(answer.retry_at,
                                   f"captcha unsolved: {answer.reason}")
                break                        # unsolved, no quota signal
            if outcome == OutcomeClass.CHALLENGE_UNKNOWN:
                if rotations < max_rot:
                    rotations += 1
                    exclude = exclude + (ctx.proxy_id,) if ctx.proxy_id \
                        else exclude
                    if rung < 3:
                        rung = 3             # the browser rung, HEADED
                        headed = True
                    continue
                if 4 in self.rungs and rung != 4:
                    rung = 4                 # botasaurus, then stop
                    continue
                break
            if outcome == OutcomeClass.RATE_LIMITED:
                if rotations < max_rot:
                    rotations += 1           # rotate, then escalate
                    exclude = exclude + (ctx.proxy_id,) if ctx.proxy_id \
                        else exclude
                    continue
                # the cause is the cooldown -> Deferred (10.2 step 7)
                until = utcnow() + timedelta(
                    seconds=(cfg.proxies.cooldown_s.rate_limited
                             if cfg else 600))
                raise Deferred(until,
                               f"rate_limited: all routes exhausted "
                               f"for {host}")
            if outcome == OutcomeClass.GEO_BLOCK:
                if rotations < max_rot:
                    rotations += 1           # a proxy for the country
                    exclude = exclude + (ctx.proxy_id,) if ctx.proxy_id \
                        else exclude
                    continue
                rung += 1
                continue
            if outcome in (OutcomeClass.HARD_BLOCK, "accept_failed"):
                if rotations < max_rot:
                    rotations += 1           # rotate, then escalate
                    exclude = exclude + (ctx.proxy_id,) if ctx.proxy_id \
                        else exclude
                    continue
                rung += 1
                continue
            if outcome == OutcomeClass.NETWORK:
                if not retried_network:
                    retried_network = True   # same rung, different proxy
                    exclude = exclude + (ctx.proxy_id,) if ctx.proxy_id \
                        else exclude
                    continue
                rung += 1                    # then escalate one rung
                retried_network = False
                exclude = ()
                continue

        if isinstance(last_outcome, OutcomeClass):
            last_outcome = last_outcome.value
        raise AccessError(last_outcome, attempts,
                          message=f"all routes exhausted for {url} "
                                  f"(last outcome {last_outcome})")

    # ---------------------------------------------------------- helpers

    def _classify(self, url: str, resp: RungResponse, *,
                  min_visible_chars: int | None, accept) -> \
            tuple[OutcomeLike, str, Challenge | None]:
        """4.2's recognition column, in order: not_found, a detected
        challenge, the firm refusals, the rate limits, the geo block,
        the JavaScript shell, the caller's accept, ok."""
        status = resp.status
        if status in (404, 410):
            return OutcomeClass.NOT_FOUND, "", None
        from buyerintel.access.challenge import detect  # A8: lazy (A8's
        # circular-import rule - access.types imports enrich.fetch)

        challenge = detect(resp.final_url or url, status=status,
                           headers=resp.headers, html=resp.html)
        if challenge is not None:
            if status in (401, 403) and challenge.confidence < 0.5:
                # 4.2: a firm refusal page with NO recognized challenge
                # (the coarse 0.4 fallback is not a recognized widget)
                return (OutcomeClass.HARD_BLOCK,
                        "firm refusal (401/403), no recognized challenge",
                        challenge)
            return _kind_to_outcome(challenge), \
                f"challenge: {challenge.kind}", challenge
        if status in (401, 403):
            return OutcomeClass.HARD_BLOCK, "", None
        if status == 429 or (status == 503 and (
                "too many requests" in resp.html.lower()
                or "retry-after" in {k.lower() for k in resp.headers})):
            return OutcomeClass.RATE_LIMITED, "", None
        if status == 451:
            return OutcomeClass.GEO_BLOCK, "", None
        if (min_visible_chars is not None
                and (status is None or status == 200)
                and _visible_chars(resp.html) < min_visible_chars):
            visible = _visible_chars(resp.html)
            return (OutcomeClass.JS_SHELL,
                    f"shell: {visible} visible chars < "
                    f"{min_visible_chars}", None)
        if accept is not None and not accept(resp.html):
            return ("accept_failed",
                    "the page failed the caller's accept", None)
        return OutcomeClass.OK, "", None

    def _solve(self, challenge: Challenge, *, now) -> Solution | Unsolved:
        """The solver chain (section 9); the injected fake in the
        tests, chain.solve in production."""
        if self._solver is not None:
            return self._solver(self.session, challenge, now=now)
        from buyerintel.access.solvers.chain import solve as chain_solve

        cfg = self.config.captcha.model_dump() if self.config else {}
        return chain_solve(self.session, challenge, cfg=cfg, now=now)

    def _breaker_check(self, key: tuple, now) -> None:
        until = self._breaker_open.get(key)
        if until is not None and until > now:
            raise Deferred(until,
                           f"breaker open for host {key[1]} until {until}")

    def _breaker_hit(self, key: tuple, now) -> None:
        from buyerintel.access.config import BreakerConfig

        b = (self.config.breaker if self.config else None) or BreakerConfig()
        hits = [t for t in self._breaker_hits.get(key, [])
                if t > now - timedelta(minutes=b.window_minutes)]
        hits.append(now)
        self._breaker_hits[key] = hits
        if len(hits) >= b.challenges:
            self._breaker_open[key] = now + timedelta(minutes=b.breaker_minutes)
            log.info("breaker OPEN for %s (exit %s) until %s",
                     key[1], key[0], self._breaker_open[key])
            if self.breaker_path is not None:
                # persist across client instances and processes (the UI
                # Access tab's 'breaker state per host and exit', M10.9.2)
                state = load_breaker_state(self.breaker_path)
                state[f"{key[0]}|{key[1]}"] = (
                    self._breaker_open[key].isoformat())
                save_breaker_state(state, self.breaker_path)

    def _pace(self, host_class: str, exit_key) -> None:
        """S4: the (exit, host class) token bucket - [min, max] seconds
        between attempts, jittered; the jittered row is scaled by the
        pair's ADAPTIVE multiplier (17.5, M10.A.7 - challenges
        lengthen it up to 4x starting, 20 clean shorten it back to
        the starting). A bucket's FIRST attempt never waits.
        M10.5.6 wires the shipped table's tuning."""
        bounds = (self._pacer.table.get(host_class)
                  or self._pacer.table.get("default") or (0, 0))
        key = (exit_key, host_class)
        interval = (float(self._rand(float(bounds[0]), float(bounds[1])))
                    * self._pacer.multiplier(exit_key, host_class))
        now = time.monotonic()
        last = self._buckets.get(key)
        wait = 0.0 if last is None else (last + interval) - now
        if wait > 0:
            self._sleep(wait)
        self._buckets[key] = max(now, time.monotonic())

    def _record_attempt(self, attempt: Attempt, host: str,
                        host_class: str) -> None:
        """10.8: every attempt into the access_attempt table - never
        silent, never fatal (the in-memory list stays the truth)."""
        try:
            from buyerintel.access.attempts import record_attempt

            record_attempt(self.session, attempt, host=host,
                           host_class=host_class)
        except Exception as exc:   # noqa: BLE001
            log.warning("attempt not recorded: %s", exc)

    def _load_cookies(self, proxy_id, profile_id, user_agent):
        """8.4's stored set - only when profile and proxy match the
        stored row (clearance cookies are bound to both)."""
        if not isinstance(profile_id, int) or proxy_id is None:
            return None
        from buyerintel.access.sessions import load_cookies

        return load_cookies(self.session, host=self._host,
                            profile_id=profile_id, proxy_id=proxy_id,
                            user_agent=user_agent)

    def _store_cookies(self, profile, proxy, host: str,
                       resp: RungResponse) -> None:
        """8.4: after a solved challenge the session cookies persist.
        A store failure (a stale profile/proxy row, a full disk) is
        logged, never fatal - the fetch itself succeeded."""
        if not resp.cookies or not isinstance((profile or {}).get("id"),
                                              int) or proxy is None:
            return
        try:
            from buyerintel.access.sessions import store_cookies

            store_cookies(self.session, host=host,
                          profile_id=profile["id"], proxy_id=proxy.id,
                          user_agent=(resp.user_agent
                                      or profile.get("user_agent") or ""),
                          cookies=list(resp.cookies))
        except Exception as exc:   # noqa: BLE001
            log.warning("session cookies not stored for %s: %s", host, exc)
