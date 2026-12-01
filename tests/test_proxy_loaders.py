"""PROXY LOADER tests (05_M10 sections 5 + 6 + 7.1, task M10.2.1 - tests
BEFORE the module).

`access/proxies.py`: the file/gateway/public loaders. Format variants per
section 5 (`scheme://user:pass@host:port` + space-separated tags + `#`
comments), normalization + url_hash (sha256 of the normalized URL), the
masked display (scheme, host and port only; the password never appears),
and THE ACCEPTANCE'S property: a credential never appears in a repr, a
log line or the database - the raw URL lives only in the in-memory
registry keyed by url_hash.

No test touches the network (A7): the public-list loader parses TEXT that
the daily job (M10.2.5) fetches.
"""
from __future__ import annotations

import hashlib
import logging

from buyerintel.db.models import Proxy

SECRET = "s3cret-pw"


def _hash_of(normalized: str) -> str:
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


# ------------------------------------------------------------ line parsing

def test_parse_every_format_variant():
    from buyerintel.access.proxies import parse_proxy_line

    plain = parse_proxy_line("http://proxy.example:8080")
    assert plain.raw_url == "http://proxy.example:8080"
    assert plain.scheme == "http" and plain.host == "proxy.example"
    assert plain.port == 8080 and plain.username is None

    creds = parse_proxy_line(f"socks5://bob:{SECRET}@h.example:1080")
    assert creds.scheme == "socks5"
    assert creds.username == "bob"
    assert creds.password == SECRET                 # in memory, on the entry
    assert creds.host == "h.example" and creds.port == 1080

    tagged = parse_proxy_line("https://u:p@gw.example:3128 country=DE kind=residential")
    assert tagged.country == "DE"
    assert tagged.tags == {"country": "DE", "kind": "residential"}


def test_parse_skips_comments_blanks_and_garbage():
    from buyerintel.access.proxies import parse_proxy_line

    assert parse_proxy_line("# a full-line comment") is None
    assert parse_proxy_line("   ") is None
    assert parse_proxy_line("http://no-port.example") is None       # no port
    assert parse_proxy_line("ftp://h.example:21") is None           # bad scheme
    assert parse_proxy_line("not a url at all") is None
    # an inline comment ends the line
    inline = parse_proxy_line("http://h.example:8080 # the fast one")
    assert inline is not None and inline.host == "h.example"
    assert inline.tags == {}                                        # comment is not tags


def test_normalization_is_case_and_space_insensitive():
    from buyerintel.access.proxies import normalize_proxy_url

    assert (normalize_proxy_url("  HTTP://Proxy.Example:8080  ")
            == "http://proxy.example:8080")
    assert (normalize_proxy_url("SOCKS5://Bob:PW@H.example:1080")
            == "socks5://Bob:PW@h.example:1080")     # creds keep their case


def test_url_hash_is_sha256_of_the_normalized_url():
    from buyerintel.access.proxies import parse_proxy_line

    entry = parse_proxy_line("  HTTP://Proxy.Example:8080  ")
    assert entry.url_hash == _hash_of("http://proxy.example:8080")
    assert len(entry.url_hash) == 64
    same = parse_proxy_line("http://proxy.example:8080")
    assert same.url_hash == entry.url_hash          # case-insensitive identity


def test_display_masks_the_password_and_shows_host_port():
    from buyerintel.access.proxies import parse_proxy_line

    creds = parse_proxy_line(f"socks5://bob:{SECRET}@h.example:1080")
    assert creds.display == "socks5://bob:***@h.example:1080"
    assert SECRET not in creds.display
    plain = parse_proxy_line("http://proxy.example:8080")
    assert plain.display == "http://proxy.example:8080"


# ------------------------------------------- THE ACCEPTANCE'S core property

def test_entry_repr_never_carries_the_raw_url_or_password():
    from buyerintel.access.proxies import parse_proxy_line

    entry = parse_proxy_line(f"http://bob:{SECRET}@h.example:8080")
    for text in (repr(entry), str(entry)):
        assert SECRET not in text                              # the password
        assert entry.raw_url not in text                       # no raw URL
        assert entry.url_hash in text                          # the hash is fine
    assert entry.raw_url == f"http://bob:{SECRET}@h.example:8080"  # memory only


def test_registry_holds_the_raw_url_in_memory_keyed_by_hash(session):
    from buyerintel.access.proxies import (
        get_raw_url,
        parse_proxy_line,
        sync_file_proxies,
    )

    entry = parse_proxy_line(f"http://bob:{SECRET}@h.example:8080")
    sync_file_proxies(session, [entry], now=None)
    assert get_raw_url(entry.url_hash) == entry.raw_url         # memory
    assert SECRET not in repr(get_raw_url)                      # no accidental repr


def test_credentials_never_reach_a_log_line(session, caplog):
    from buyerintel.access.proxies import parse_proxy_line, sync_file_proxies

    entry = parse_proxy_line(f"http://bob:{SECRET}@h.example:8080")
    with caplog.at_level(logging.DEBUG, logger="buyerintel"):
        sync_file_proxies(session, [entry], now=None)
    joined = " ".join(r.getMessage() for r in caplog.records)
    assert SECRET not in joined


def test_credentials_never_reach_the_database(session):
    from buyerintel.access.proxies import parse_proxy_line, sync_file_proxies

    sync_file_proxies(session, [
        parse_proxy_line(f"http://bob:{SECRET}@h.example:8080"),
        parse_proxy_line("http://plain.example:3128"),
    ], now=None)
    everything = ""
    for row in session.query(Proxy).all():
        everything += repr(row) + str(row.__dict__)
    assert SECRET not in everything and "bob@" not in everything
    row = session.query(Proxy).filter_by(
        url_hash=_hash_of(f"http://bob:{SECRET}@h.example:8080")).one()
    assert row.display == "http://bob:***@h.example:8080"       # masked display
    assert row.url_hash == _hash_of(f"http://bob:{SECRET}@h.example:8080")


# ------------------------------------------------------------ file syncing

def test_sync_file_proxies_upserts_idempotently(session):
    from buyerintel.access.proxies import parse_proxy_line, sync_file_proxies

    lines = ["http://a.example:1 country=DE kind=residential",
             f"socks5://u:{SECRET}@b.example:2"]
    entries = [parse_proxy_line(line) for line in lines]
    first = sync_file_proxies(session, entries, now=None)
    assert first["added"] == 2 and first["dead"] == 0
    again = sync_file_proxies(session, entries, now=None)
    assert again["added"] == 0                                  # idempotent
    assert session.query(Proxy).count() == 2
    row = session.query(Proxy).filter_by(
        url_hash=_hash_of("http://a.example:1")).one()
    assert row.country == "DE" and row.tags["kind"] == "residential"
    assert row.kind == "residential" and row.source == "file"
    assert row.status == "active"


def test_sync_file_proxies_marks_disappeared_entries_dead(session):
    from buyerintel.access.proxies import parse_proxy_line, sync_file_proxies

    sync_file_proxies(session, [parse_proxy_line("http://a.example:1")], now=None)
    stats = sync_file_proxies(session, [parse_proxy_line("http://b.example:2")],
                              now=None)
    assert stats["dead"] == 1 and stats["added"] == 1
    dead = session.query(Proxy).filter_by(
        url_hash=_hash_of("http://a.example:1")).one()
    assert dead.status == "dead"
    alive = session.query(Proxy).filter_by(
        url_hash=_hash_of("http://b.example:2")).one()
    assert alive.status == "active"


def test_sync_file_proxies_revives_a_dead_entry(session):
    from buyerintel.access.proxies import parse_proxy_line, sync_file_proxies

    line = parse_proxy_line("http://a.example:1")
    sync_file_proxies(session, [], now=None)             # empty file -> dead
    sync_file_proxies(session, [line], now=None)         # back in the file
    row = session.query(Proxy).one()
    assert row.status == "active"


def test_sync_file_proxies_keeps_public_and_gateway_rows(session):
    """Only FILE-sourced rows go dead when the file changes."""
    from buyerintel.access.proxies import parse_proxy_line, sync_file_proxies

    session.add(Proxy(url_hash="f" * 64, display="http://gw.example:1",
                      scheme="http", kind="gateway", source="gateway",
                      status="active"))
    session.commit()
    sync_file_proxies(session, [parse_proxy_line("http://a.example:1")], now=None)
    gw = session.query(Proxy).filter_by(source="gateway").one()
    assert gw.status == "active"                         # not the file's business


# ---------------------------------------------------------------- gateways

def test_gateway_entries_load_from_the_config_block(session):
    from buyerintel.access.proxies import sync_gateways

    cfg = [{"name": "gw1", "url": f"http://user:{SECRET}@gw.example:9000",
            "country": "ANY", "sticky_minutes": 10}]
    stats = sync_gateways(session, cfg, now=None)
    assert stats["added"] == 1
    row = session.query(Proxy).filter_by(kind="gateway").one()
    assert row.source == "gateway" and row.scheme == "http"
    assert SECRET not in row.display and row.display.endswith("gw.example:9000")
    # idempotent
    assert sync_gateways(session, cfg, now=None)["added"] == 0


# ------------------------------------------------------------ public lists

def test_public_list_parser_handles_host_port_lines():
    from buyerintel.access.proxies import parse_public_list

    text = ("1.2.3.4:8080\n"
            "5.6.7.8:3128\n"
            "# comment line\n"
            "not-a-proxy\n"
            "9.9.9.9:80\n")
    entries = parse_public_list(text)
    assert len(entries) == 3
    assert all(e.scheme == "http" and e.kind == "public" and e.source == "public"
               for e in entries)
    assert entries[0].display == "http://1.2.3.4:8080"


def test_sync_public_proxies_caps_the_pool_and_is_idempotent(session):
    from buyerintel.access.proxies import parse_public_list, sync_public_proxies

    text = "\n".join(f"10.0.0.{i}:8080" for i in range(1, 11))
    stats = sync_public_proxies(session, parse_public_list(text),
                                max_pool=5, now=None)
    assert stats["added"] == 5                           # capped at max_pool
    assert session.query(Proxy).filter_by(source="public").count() == 5
    again = sync_public_proxies(session, parse_public_list(text),
                                max_pool=5, now=None)
    assert again["added"] == 0                           # idempotent
