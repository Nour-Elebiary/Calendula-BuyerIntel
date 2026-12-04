"""The GDELT news-volume signal (the owner's adoption, M10.9.10):
the DOC 2.0 API (free, NO key) - the media-attention signal per
product, feeding the market signals alongside PubMed/FX/trends.

The response shape is captured LIVE (2026-12-04, the capture log):
GET https://api.gdeltproject.org/api/v2/doc/doc?query=<q>&mode=artlist
&format=json&maxrecords=N&sort=datedesc
-> {"articles": [{url, url_mobile, title, seendate ("20261203T013000Z"),
socialimage, domain, language, sourcecountry}, ...]}

Stored: one market_signal per (product, term) - the article count as
the value, the articles in raw_json. A7: polite_get is faked with the
captured fixture shape; no network in the suite.
"""

from __future__ import annotations

from buyerintel.market import signals as sig_mod


def _fake_polite_get(monkeypatch, payload=None, *, error=None):
    calls = []

    def fake(url, **kw):
        calls.append(url)
        if error is not None:
            raise error

        class _R:
            def json(self):
                return payload or {"articles": [
                    {"url": "https://a.example/x", "title": "tea exports rise",
                     "seendate": "20261203T013000Z", "domain": "a.example",
                     "language": "English", "sourcecountry": "India"},
                    {"url": "https://b.example/y", "title": "herbal import boom",
                     "seendate": "20261202T063000Z", "domain": "b.example",
                     "language": "Indonesian", "sourcecountry": "Indonesia"},
                ]}

        return _R()

    monkeypatch.setattr(sig_mod, "polite_get", fake)
    return calls


def _session_with_product(session):
    from buyerintel.db.models import Product

    product = Product(name="Chamomile", latin_name="Matricaria chamomilla")
    session.add(product)
    session.commit()
    return product


def test_fetch_gdelt_news_stores_a_signal_per_product(session, monkeypatch):
    _session_with_product(session)
    _fake_polite_get(monkeypatch)
    stats = sig_mod.fetch_gdelt_news(session)
    assert stats.gdelt_calls == 1
    assert stats.gdelt_signals == 1
    assert not stats.errors
    rows = session.execute(
        __import__("sqlalchemy").text(
            "SELECT source, subject, value FROM market_signal "
            "WHERE source='gdelt'")).all()
    assert len(rows) == 1
    assert "Chamomile" in rows[0][1]
    assert rows[0][2] == 2  # the article count


def test_the_query_carries_the_terms_and_sorting(session, monkeypatch):
    _session_with_product(session)
    calls = _fake_polite_get(monkeypatch)
    sig_mod.fetch_gdelt_news(session)
    assert len(calls) == 1
    assert "Chamomile%20OR%20Matricaria" in calls[0].replace("+", "%20")
    assert "mode=artlist" in calls[0] and "format=json" in calls[0]


def test_one_bad_product_does_not_stop_the_run(session, monkeypatch):
    from buyerintel.db.models import Product

    session.add(Product(name="Chamomile"))
    session.add(Product(name="Peppermint"))
    session.commit()

    def flaky(url, **kw):
        if "Peppermint" in url:
            raise RuntimeError("timeout")

        class _R:
            def json(self):
                return {"articles": []}

        return _R()

    monkeypatch.setattr(sig_mod, "polite_get", flaky)
    stats = sig_mod.fetch_gdelt_news(session)
    assert stats.gdelt_calls == 2
    assert any("Peppermint" in e for e in stats.errors)


def test_gdelt_runs_in_the_signals_aggregate(session, monkeypatch):
    """fetch_signals includes the GDELT pass (the scheduler task picks
    it up with no new wiring)."""
    from buyerintel.db.models import Product

    session.add(Product(name="Chamomile"))
    session.commit()
    # fx/trends/pubmed hit the network - fake them all; only gdelt runs
    monkeypatch.setattr(sig_mod, "fetch_fx_rates", lambda s, **kw:
                        sig_mod.SignalStats())
    monkeypatch.setattr(sig_mod, "fetch_pubmed_counts", lambda s, **kw:
                        sig_mod.SignalStats())
    monkeypatch.setattr(sig_mod, "fetch_trends", lambda s, **kw:
                        sig_mod.SignalStats())
    calls = _fake_polite_get(monkeypatch)
    stats = sig_mod.fetch_signals(session, include_trends=True)
    assert stats.gdelt_calls == 1
    assert any("gdelt" in c for c in calls)


def test_market_yaml_has_the_gdelt_block():
    from buyerintel.config import load_yaml

    cfg = load_yaml("market.yaml").get("gdelt") or {}
    assert cfg["base_url"].startswith("https://api.gdeltproject.org")
    assert int(cfg["max_records"]) >= 10
    assert cfg["enabled"] is True
