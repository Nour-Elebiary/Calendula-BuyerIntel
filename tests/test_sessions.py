"""SESSION STORE tests (05_M10 section 8.4, task M10.3.3 - tests BEFORE
the module).

`access/sessions.py`:

- `store_cookies(session, *, host, profile_id, proxy_id, user_agent,
  cookies, now=)` - the HTTP rungs' cookie store in `session_state`
  per (host, profile, proxy) with the user agent that EARNED them and
  an expiry (the cookie's own expiry, otherwise one hour - 8.4). The
  row's expires_at is the EARLIEST of the cookies' own expiries (the
  conservative reading: reuse stops when ANY cookie is stale).
- `load_cookies(session, *, host, profile_id, proxy_id, user_agent,
  now=)` - a stored cookie set is reused ONLY when the profile's user
  agent AND the proxy match the ones stored ('because clearance cookies
  are bound to both'); an expired set is deleted, not served.
- `cookies_as_dict(cookies)` - the rung-2 dict[str, str] shape from the
  stored list (M10.3.2 left the conversion here).
- `ensure_user_data_dir(profile_id, ...)` - 8.4's user_data_dir =
  data/profiles/<profile id>, created lazily (the browser rung's
  persistent consent-cookie directory - it survives a reload by being
  a real directory).

A2, enforced by construction: the ONLY writer of session_state is the
fetch path - nothing here touches the owner's own browser, and no
test touches the network (A7).
"""
from __future__ import annotations

from datetime import UTC, timedelta

import pytest

from buyerintel.access.profiles import generate_profile
from buyerintel.access.proxies import parse_proxy_line
from buyerintel.db.models import FingerprintProfile, Proxy, SessionState
from buyerintel.timeutil import utcnow

NOW = utcnow() + timedelta(hours=1)

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/152.0.0.0 Safari/537.36"
CLEARANCE = [{"name": "cf_clearance", "value": "tok123", "domain": ".h1.example"},
             {"name": "consent", "value": "yes"}]


@pytest.fixture()
def ids(session):
    """A real profile row and a real proxy row (the FKs are real)."""
    spec = generate_profile("DE")
    profile = FingerprintProfile(spec=spec, country="DE")
    session.add(profile)
    entry = parse_proxy_line("http://s1:p@10.6.0.1:8080")
    proxy = Proxy(url_hash=entry.url_hash, display=entry.display,
                  scheme=entry.scheme, kind=entry.kind, source="file",
                  status="active", added_at=NOW - timedelta(hours=1))
    session.add(proxy)
    session.commit()
    return profile.id, proxy.id


# ------------------------------------------------------------------ reuse

def test_store_then_load_roundtrip(session, ids):
    from buyerintel.access.sessions import load_cookies, store_cookies

    profile_id, proxy_id = ids
    store_cookies(session, host="h1.example", profile_id=profile_id,
                  proxy_id=proxy_id, user_agent=UA, cookies=CLEARANCE,
                  now=NOW)
    loaded = load_cookies(session, host="h1.example", profile_id=profile_id,
                          proxy_id=proxy_id, user_agent=UA, now=NOW)
    assert loaded == CLEARANCE


def test_reuse_requires_the_same_user_agent(session, ids):
    from buyerintel.access.sessions import load_cookies, store_cookies

    profile_id, proxy_id = ids
    store_cookies(session, host="h1.example", profile_id=profile_id,
                  proxy_id=proxy_id, user_agent=UA, cookies=CLEARANCE,
                  now=NOW)
    # clearance cookies are bound to the user agent that earned them
    loaded = load_cookies(session, host="h1.example", profile_id=profile_id,
                          proxy_id=proxy_id, user_agent="Another UA/1.0",
                          now=NOW)
    assert loaded is None


def test_reuse_requires_the_same_proxy(session, ids):
    from buyerintel.access.sessions import load_cookies, store_cookies

    profile_id, proxy_id = ids
    store_cookies(session, host="h1.example", profile_id=profile_id,
                  proxy_id=proxy_id, user_agent=UA, cookies=CLEARANCE,
                  now=NOW)
    loaded = load_cookies(session, host="h1.example", profile_id=profile_id,
                          proxy_id=proxy_id + 1, user_agent=UA, now=NOW)
    assert loaded is None


def test_reuse_requires_the_same_host_and_profile(session, ids):
    from buyerintel.access.sessions import load_cookies, store_cookies

    profile_id, proxy_id = ids
    store_cookies(session, host="h1.example", profile_id=profile_id,
                  proxy_id=proxy_id, user_agent=UA, cookies=CLEARANCE,
                  now=NOW)
    assert load_cookies(session, host="other.example",
                        profile_id=profile_id, proxy_id=proxy_id,
                        user_agent=UA, now=NOW) is None
    assert load_cookies(session, host="h1.example",
                        profile_id=profile_id + 1, proxy_id=proxy_id,
                        user_agent=UA, now=NOW) is None


# ----------------------------------------------------------------- expiry

def test_expired_set_is_deleted_not_served(session, ids):
    from buyerintel.access.sessions import load_cookies, store_cookies

    profile_id, proxy_id = ids
    store_cookies(session, host="h1.example", profile_id=profile_id,
                  proxy_id=proxy_id, user_agent=UA, cookies=CLEARANCE,
                  now=NOW - timedelta(hours=2))
    # the one-hour default ran out
    loaded = load_cookies(session, host="h1.example", profile_id=profile_id,
                          proxy_id=proxy_id, user_agent=UA, now=NOW)
    assert loaded is None
    assert session.query(SessionState).count() == 0   # housekeeping


def _epoch(dt):
    """A true epoch for a NAIVE-UTC datetime (the cookie 'expires' shape):
    .timestamp() alone would interpret it in LOCAL time."""
    return dt.replace(tzinfo=UTC).timestamp()


def test_cookie_own_expiry_wins_over_the_one_hour_default(session, ids):
    from buyerintel.access.sessions import load_cookies, store_cookies

    profile_id, proxy_id = ids
    own = [{"name": "c", "value": "v", "expires": _epoch(NOW + timedelta(hours=2))}]
    store_cookies(session, host="h1.example", profile_id=profile_id,
                  proxy_id=proxy_id, user_agent=UA, cookies=own, now=NOW)
    row = session.query(SessionState).one()
    assert row.expires_at == (NOW + timedelta(hours=2)).replace(microsecond=0)
    # 90 minutes later the cookie's OWN expiry still holds the set
    loaded = load_cookies(session, host="h1.example", profile_id=profile_id,
                          proxy_id=proxy_id, user_agent=UA,
                          now=NOW + timedelta(minutes=90))
    assert loaded == own


def test_earliest_expiry_wins_and_session_cookies_default_to_one_hour(
        session, ids):
    """Conservative: the row expires when the FIRST cookie expires; a
    Playwright session cookie (expires <= 0) gets the one-hour default."""
    from buyerintel.access.sessions import store_cookies

    profile_id, proxy_id = ids
    cookies = [
        {"name": "short", "value": "s",
         "expires": _epoch(NOW + timedelta(minutes=30))},
        {"name": "long", "value": "l",
         "expires": _epoch(NOW + timedelta(hours=2))},
        {"name": "session-cookie", "value": "sc", "expires": -1},
    ]
    store_cookies(session, host="h1.example", profile_id=profile_id,
                  proxy_id=proxy_id, user_agent=UA, cookies=cookies, now=NOW)
    row = session.query(SessionState).one()
    assert row.expires_at == (NOW + timedelta(minutes=30)).replace(microsecond=0)


def test_garbage_cookies_are_skipped(session, ids):
    """Cookies without a name, or with an unparsable expiry, must not
    poison the store."""
    from buyerintel.access.sessions import store_cookies

    profile_id, proxy_id = ids
    cookies = [{"value": "no-name"}, {"name": "ok", "value": "v"},
               {"name": "weird", "value": "w", "expires": "not-a-number"}]
    store_cookies(session, host="h1.example", profile_id=profile_id,
                  proxy_id=proxy_id, user_agent=UA, cookies=cookies, now=NOW)
    row = session.query(SessionState).one()
    assert row.expires_at == NOW + timedelta(hours=1)


# ------------------------------------------------------------------ upsert

def test_store_overwrites_the_same_key(session, ids):
    """The UNIQUE (host, profile, proxy) row: a second store REPLACES the
    cookies and the earning user agent - it never duplicates."""
    from buyerintel.access.sessions import load_cookies, store_cookies

    profile_id, proxy_id = ids
    store_cookies(session, host="h1.example", profile_id=profile_id,
                  proxy_id=proxy_id, user_agent=UA, cookies=CLEARANCE,
                  now=NOW)
    fresh = [{"name": "cf_clearance", "value": "tok456"}]
    store_cookies(session, host="h1.example", profile_id=profile_id,
                  proxy_id=proxy_id, user_agent=UA + " v2", cookies=fresh,
                  now=NOW + timedelta(minutes=5))
    assert session.query(SessionState).count() == 1
    loaded = load_cookies(session, host="h1.example", profile_id=profile_id,
                          proxy_id=proxy_id, user_agent=UA + " v2",
                          now=NOW + timedelta(minutes=5))
    assert loaded == fresh               # the new set + the new UA
    # the OLD user agent no longer matches
    assert load_cookies(session, host="h1.example", profile_id=profile_id,
                        proxy_id=proxy_id, user_agent=UA,
                        now=NOW + timedelta(minutes=5)) is None


# -------------------------------------------------------------- persistence

def test_persistence_across_a_reload(session_db):
    """THE ACCEPTANCE: the stored set survives a session close + a NEW
    session (the DB row is the store, not a memory dict). The rows are
    created through get_session() so they live in the SAME db the CLI
    and worker see."""
    from buyerintel.access.profiles import generate_profile
    from buyerintel.access.proxies import parse_proxy_line
    from buyerintel.access.sessions import load_cookies, store_cookies
    from buyerintel.db.engine import get_session
    from buyerintel.db.models import FingerprintProfile, Proxy

    profile = FingerprintProfile(spec=generate_profile("DE"), country="DE")
    entry = parse_proxy_line("http://s2:p@10.6.0.2:8080")
    proxy = Proxy(url_hash=entry.url_hash, display=entry.display,
                  scheme=entry.scheme, kind=entry.kind, source="file",
                  status="active", added_at=NOW - timedelta(hours=1))
    s1 = get_session()
    s1.add_all([profile, proxy])
    s1.commit()
    profile_id, proxy_id = profile.id, proxy.id
    store_cookies(s1, host="h1.example", profile_id=profile_id,
                  proxy_id=proxy_id, user_agent=UA, cookies=CLEARANCE,
                  now=NOW)
    s1.close()                            # the reload

    s2 = get_session()
    loaded = load_cookies(s2, host="h1.example", profile_id=profile_id,
                          proxy_id=proxy_id, user_agent=UA, now=NOW)
    s2.close()
    assert loaded == CLEARANCE


def test_user_data_dir_is_created_and_persists(tmp_path):
    """8.4: user_data_dir = data/profiles/<profile id>, created lazily;
    as a real directory it survives a reload; idempotent."""
    from buyerintel.access.sessions import ensure_user_data_dir

    first = ensure_user_data_dir("abc123", persist_dir="data/profiles",
                                 base=tmp_path)
    assert first.is_dir()
    assert first.resolve() == (tmp_path / "data" / "profiles" / "abc123").resolve()
    # idempotent + the same path again
    again = ensure_user_data_dir("abc123", persist_dir="data/profiles",
                                 base=tmp_path)
    assert again == first and again.is_dir()


# ------------------------------------------------------------- rung shapes

def test_cookies_as_dict_gives_the_rung2_shape():
    from buyerintel.access.sessions import cookies_as_dict

    cookies = [{"name": "cf_clearance", "value": "tok", "domain": ".x"},
               {"name": "consent", "value": "yes"},
               {"value": "no-name-skipped"}]
    assert cookies_as_dict(cookies) == {"cf_clearance": "tok",
                                        "consent": "yes"}
    assert cookies_as_dict(None) == {}
