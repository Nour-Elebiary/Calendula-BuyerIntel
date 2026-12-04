"""The bulk-dataset connector (M10.9.11.4, the owner's adoption):
published bulk CSV/TSV files (USDA GATS bulk, FAOSTAT bulk downloads,
any agency's dataset file) fetched over HTTP and imported into
trade_flow by DELEGATING to the tested trademap importer (the
delimiter sniff, the preamble skip, the column aliases, the idempotent
upserts) - no new parsing, one fetch seam.

A7: the fetch is faked; no network in the suite.
"""

from __future__ import annotations

from buyerintel.market.bulk import import_bulk_csv

# a GATS-shaped bulk CSV: preamble, semicolon delimiter, the aliased
# columns (the importer's own broad alias set)
BULK = """Some agency notes; ignore this line
And another preamble line
Reporter;Partner;HS Code;Year;Trade value (USD);Netweight (kg)
Egypt;USA;0909;2024;1250000;83000
Egypt;DEU;0909;2024;640000;41000
"""

GARBAGE = "<html><body>login required</body></html>"


def _fake_fetch(monkeypatch, payload: bytes | Exception):
    from buyerintel.market import bulk as mod

    if isinstance(payload, Exception):
        monkeypatch.setattr(mod, "_default_fetch",
                            lambda url: (_ for _ in ()).throw(payload))
        return

    def fetch(url):
        assert url.startswith("https://")
        return payload

    monkeypatch.setattr(mod, "_default_fetch", fetch)


def test_bulk_csv_creates_trade_flow_rows(session, monkeypatch):
    _fake_fetch(monkeypatch, BULK.encode("utf-8"))
    out = import_bulk_csv(session, "https://data.example/gats_0909.csv",
                          source="gats_bulk")
    assert out.flows_created == 2
    assert not out.errors
    from sqlalchemy import text as sqltext

    rows = session.execute(
        sqltext("SELECT reporter, partner, hs, period, value_usd "
                "FROM trade_flow ORDER BY partner")).all()
    assert len(rows) == 2
    assert rows[0][1] == "DEU"
    assert rows[0][4] == 640000.0


def test_bulk_is_idempotent(session, monkeypatch):
    _fake_fetch(monkeypatch, BULK.encode("utf-8"))
    out1 = import_bulk_csv(session, "https://data.example/g.csv",
                           source="gats_bulk")
    out2 = import_bulk_csv(session, "https://data.example/g.csv",
                           source="gats_bulk")
    assert out1.flows_created == 2
    assert out2.flows_created == 0  # the upserts dedupe


def test_a_fetch_failure_is_honest(session, monkeypatch):
    _fake_fetch(monkeypatch, RuntimeError("refused"))
    out = import_bulk_csv(session, "https://data.example/g.csv")
    assert out.flows_created == 0
    assert out.errors and "fetch" in out.errors[0]


def test_garbage_body_is_an_honest_error(session, monkeypatch):
    _fake_fetch(monkeypatch, GARBAGE.encode("utf-8"))
    out = import_bulk_csv(session, "https://data.example/g.csv")
    assert out.flows_created == 0
    assert out.errors and "parse" in out.errors[0]


def test_market_yaml_has_the_bulk_block():
    from buyerintel.config import load_yaml

    cfg = load_yaml("market.yaml").get("bulk") or {}
    assert cfg["enabled"] is True
    assert int(cfg["max_bytes"]) > 0
