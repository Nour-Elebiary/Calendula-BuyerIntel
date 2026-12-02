"""PROFILE POOL tests (05_M10 section 8.3, task M10.3.4 - tests BEFORE
the code, in access/profiles.py per section 8's file list).

- `take_profile(session, country, *, profiles, now=)`: a request takes
  an ACTIVE profile that fits the proxy's country (generating one if
  none fits), least-recently-used first; the pool keeps at most
  `pool_size` active profiles - when the cap is full and none fits, the
  LRU active profile is retired and the new one is generated.
- `record_use(session, profile, *, profiles, now=)`: uses += 1,
  last_used_at = now; after `rotate_after_requests` requests the
  profile is RETIRED and the next take generates a new one.
- `record_block(session, profile, *, profiles, now=)`: blocks += 1;
  after a block, when `rotate_after_block` is true, the profile is
  retired immediately.
- `retire(session, profile)`: retired = True - the ROW IS KEPT for
  statistics (blocks, uses).

Section 7.6/8.5 style: pure unit tests with a fake clock; no external
network (generation uses browserforge's local data files only).
"""
from __future__ import annotations

from datetime import timedelta

from buyerintel.access.config import ProfilesConfig
from buyerintel.access.profiles import (
    record_block,
    record_use,
    retire,
    take_profile,
    validate,
)
from buyerintel.db.models import FingerprintProfile
from buyerintel.timeutil import utcnow

NOW = utcnow() + timedelta(hours=1)

CFG = ProfilesConfig()      # pool_size=12, rotate_after_requests=40, rotate_after_block=True


def _all(session):
    return session.query(FingerprintProfile).order_by(
        FingerprintProfile.id).all()


def _active(session):
    return [p for p in _all(session) if not p.retired]


# ------------------------------------------------------------ lazy pool

def test_pool_generates_lazily_and_persists(session):
    """8.3: profiles are 'created lazily and persisted' - the first take
    for a country generates + persists a row whose spec passes the
    validator and whose user_data_dir exists."""

    row = take_profile(session, "DE", profiles=CFG, now=NOW)
    assert row is not None and row.country == "DE" and not row.retired
    assert row.uses == 0 and row.blocks == 0
    validate(row.spec)                    # the persisted spec is valid
    assert row.spec["country"] == "DE"
    assert row.user_data_dir and "data/profiles" in row.user_data_dir.replace(
        "\\", "/")


def test_take_returns_the_same_fitting_profile_until_rotation(session):
    first = take_profile(session, "DE", profiles=CFG, now=NOW)
    record_use(session, first, profiles=CFG, now=NOW)
    assert take_profile(session, "DE", profiles=CFG, now=NOW).id == first.id
    # only a rotated (retired) profile forces a fresh generation
    retire(session, first)
    fresh = take_profile(session, "DE", profiles=CFG, now=NOW)
    assert fresh.id != first.id and not fresh.retired


def test_take_fits_the_proxys_country(session):
    de = take_profile(session, "DE", profiles=CFG, now=NOW)
    record_use(session, de, profiles=CFG, now=NOW)
    us = take_profile(session, "US", profiles=CFG, now=NOW)
    assert us.country == "US" and us.id != de.id
    # the DE profile still answers the DE request (it is the only fit)
    assert take_profile(session, "DE", profiles=CFG, now=NOW).id == de.id


def test_take_for_a_countryless_proxy_returns_any_active(session):
    """A proxy without a country tag imposes no fit - any active profile
    answers; an empty pool falls back to the geo table's first country
    (the owner's home, EG - logged in DECISIONS)."""
    any_profile = take_profile(session, None, profiles=CFG, now=NOW)
    assert any_profile is not None and any_profile.country == "EG"


# ------------------------------------------------- THE ACCEPTANCE: rotation

def test_rotation_after_n_requests(session):
    """THE ACCEPTANCE (half 1): after rotate_after_requests requests the
    profile is retired and a NEW ONE is generated; the retired row is
    kept for statistics."""
    cfg = ProfilesConfig(rotate_after_requests=3)
    row = take_profile(session, "DE", profiles=cfg, now=NOW)
    for i in range(1, 3):
        assert record_use(session, row, profiles=cfg,
                          now=NOW + timedelta(minutes=i)) is False
    assert not row.retired and row.uses == 2
    # the THIRD use rotates
    assert record_use(session, row, profiles=cfg,
                      now=NOW + timedelta(minutes=3)) is True
    session.refresh(row)
    assert row.retired is True and row.uses == 3 and row.blocks == 0
    # the next take generates a FRESH profile (uses=0, not retired)...
    fresh = take_profile(session, "DE", profiles=cfg,
                         now=NOW + timedelta(minutes=4))
    assert fresh.id != row.id and not fresh.retired and fresh.uses == 0
    # ...and the retired row is still there for the statistics
    stats = session.query(FingerprintProfile).filter_by(id=row.id).one()
    assert stats.retired is True and stats.uses == 3


def test_rotation_after_block(session):
    """THE ACCEPTANCE (half 2): after a block, when rotate_after_block is
    true, the profile is retired immediately; with the flag off it is
    only counted."""
    cfg = ProfilesConfig(rotate_after_block=True)
    row = take_profile(session, "US", profiles=cfg, now=NOW)
    assert record_block(session, row, profiles=cfg, now=NOW) is True
    session.refresh(row)
    assert row.retired is True and row.blocks == 1 and row.uses == 0
    fresh = take_profile(session, "US", profiles=cfg, now=NOW)
    assert fresh.id != row.id

    cfg = ProfilesConfig(rotate_after_block=False)
    keeper = take_profile(session, "JP", profiles=cfg, now=NOW)
    assert record_block(session, keeper, profiles=cfg, now=NOW) is False
    session.refresh(keeper)
    assert keeper.retired is not True and keeper.blocks == 1
    # 8.3's literal rule: the (only) fitting profile is still reused
    assert take_profile(session, "JP", profiles=cfg, now=NOW).id == keeper.id


def test_retire_keeps_the_row_for_statistics(session):
    """8.3: 'retired profiles keep their rows for statistics (blocks,
    uses)' - retire() never deletes."""
    row = take_profile(session, "FR", profiles=CFG, now=NOW)
    record_use(session, row, profiles=CFG, now=NOW)
    record_block(session, row, profiles=CFG, now=NOW)
    retire(session, row)
    session.refresh(row)
    assert row.retired is True
    assert row.uses == 1 and row.blocks == 1
    assert session.query(FingerprintProfile).filter_by(id=row.id).one()


# ------------------------------------------------------------- the cap

def test_pool_size_cap_retires_the_lru_to_fit_a_new_country(session):
    """8.3: 'Keep profiles.pool_size active profiles' - at the cap, a new
    country's profile retires the LRU ACTIVE one (any country; a never-
    used profile counts as least recently used)."""
    cfg = ProfilesConfig(pool_size=2)
    de = take_profile(session, "DE", profiles=cfg, now=NOW)
    record_use(session, de, profiles=cfg, now=NOW)
    fr = take_profile(session, "FR", profiles=cfg, now=NOW)
    record_use(session, fr, profiles=cfg, now=NOW + timedelta(minutes=1))
    assert len(_active(session)) == 2
    jp = take_profile(session, "JP", profiles=cfg, now=NOW + timedelta(minutes=2))
    assert jp.country == "JP"
    session.refresh(de)
    session.refresh(fr)
    assert de.retired is True                    # the OLDEST use retired...
    assert fr.retired is not True                # ...not the newer one
    active = _active(session)
    assert sorted(p.country for p in active) == ["FR", "JP"]
    assert len(active) == cfg.pool_size


def test_cap_never_counts_retired_rows(session):
    """The cap counts ACTIVE profiles only - retired rows (statistics)
    never block a fresh generation."""
    cfg = ProfilesConfig(pool_size=1)
    first = take_profile(session, "DE", profiles=cfg, now=NOW)
    record_use(session, first, profiles=cfg,
               now=NOW)  # below rotate_after_requests, so retire manually
    retire(session, first)
    second = take_profile(session, "DE", profiles=cfg, now=NOW)
    assert second.id != first.id and not second.retired
    assert len(_active(session)) == 1
