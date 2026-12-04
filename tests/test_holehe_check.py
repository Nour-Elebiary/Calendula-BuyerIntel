"""The holehe email-registration OSINT check (the owner's override,
2026-12-04 - previously skipped, now adopted with the risk recorded).

holehe checks whether an email is registered on ~120 services by
driving each service's own password-recovery endpoint. It accesses no
account; the risk (services see the recovery attempts) is the owner's
accepted trade for the accuracy gain. A7: every test runs the FAKE
site functions - the real modules' ~120 outbound requests never run in
the suite.

The surface (introspected 2026-12-04, holehe installed source):
`core.import_submodules("holehe.modules")` -> the module dict;
`core.get_functions(modules)` -> the async site functions; each takes
`(email, client, out)` and appends dicts {name, domain, method,
rateLimit, exists, emailrecovery, phoneNumber, others}; the client is
an httpx.AsyncClient(timeout=...); the modules run concurrently under
trio.
"""

from __future__ import annotations

from buyerintel.db.models import Company, ContactPoint


def _site(name: str, domain: str, *, exists: bool, rate: bool = False):
    """A fake holehe site function (the launch_module contract)."""

    async def _fn(email, client, out):
        out.append({"name": name, "domain": domain, "method": "register",
                    "frequent_rate_limit": False, "rateLimit": rate,
                    "exists": exists, "emailrecovery": None,
                    "phoneNumber": None, "others": None})

    return _fn


def test_check_email_services_summarizes_the_fake_sites():
    from buyerintel.enrich.holehe_check import check_email_services

    out = check_email_services(
        "buyer@acme.example",
        site_functions=[_site("github", "github.com", exists=True),
                        _site("xing", "xing.com", exists=False),
                        _site("amazon", "amazon.com", exists=False,
                              rate=True)])
    assert out["checked"] == 3
    assert out["exists_on"] == ["github.com"]   # the rate-limited site
    # reports nothing (its answer is meaningless)
    assert out["rate_limited"] == 1
    assert out["missing_package"] is False


def test_check_email_services_is_an_honest_skip_without_the_package(monkeypatch):
    import buyerintel.enrich.holehe_check as hc

    def boom(*_a):
        raise ModuleNotFoundError("holehe")

    monkeypatch.setattr(hc, "_import_holehe", boom)
    out = hc.check_email_services("buyer@acme.example")
    assert out["missing_package"] is True and out["checked"] == 0


def test_check_email_services_handles_a_site_that_raises():
    from buyerintel.enrich.holehe_check import check_email_services

    async def bad(email, client, out):
        raise RuntimeError("boom")

    out = check_email_services("buyer@acme.example",
                               site_functions=[bad,
                                               _site("github", "github.com",
                                                     exists=True)])
    assert out["checked"] == 2
    assert out["errors"] == 1
    assert out["exists_on"] == ["github.com"]


def _stub_engine(monkeypatch):
    """The deep job's real stages (s3/s4/s6) hit the search router -
    the tests stub the engine (A7: nothing leaves the machine; the
    holehe sweep under test is monkeypatched separately)."""
    from types import SimpleNamespace

    import buyerintel.pipeline.jobs.enrich as enrich_mod

    monkeypatch.setattr(enrich_mod, "_make_engine",
                        lambda s: SimpleNamespace(
                            run_stages=lambda c, stages: {}))


def test_the_deep_job_runs_the_sweep_and_raises_the_confidence(
        session, monkeypatch):
    """ENRICH_DEEP sweeps the company's unverified emails; a holehe
    `exists` hit raises the contact's confidence and marks it
    `registered` - a real verification signal, never faked on a miss."""
    import buyerintel.pipeline.jobs.enrich as enrich_mod
    from buyerintel.pipeline.registry import REGISTRY

    _stub_engine(monkeypatch)
    company = Company(canonical_name="Acme Import GmbH",
                      domain="acme.example", tier=1)
    session.add(company)
    session.flush()
    cp = ContactPoint(owner_type="company", owner_id=company.id,
                      kind="email", value="buyer@acme.example",
                      verified_status="pattern-guessed", confidence=0.3)
    session.add(cp)
    session.commit()

    sweep = {"emails": []}

    def fake_check(email, **kw):
        sweep["emails"].append(email)
        return {"checked": 3, "exists_on": ["github.com", "xing.com"],
                "rate_limited": 0, "missing_package": False, "errors": 0}

    monkeypatch.setattr(enrich_mod, "_holehe_check", fake_check)
    REGISTRY["ENRICH_DEEP"](session, type(
        "I", (), {"entity_id": company.id, "payload": {},
                  "job_type": "ENRICH_DEEP"})())
    session.commit()
    assert sweep["emails"] == ["buyer@acme.example"]
    assert cp.verified_status == "registered"
    assert cp.confidence >= 0.7


def test_the_sweep_never_touches_published_or_verified_contacts(session,
                                                                monkeypatch):
    """A contact that is already `published`/`verified` does not need
    the registration evidence - the sweep leaves it (and spends
    nothing)."""
    import buyerintel.pipeline.jobs.enrich as enrich_mod
    from buyerintel.pipeline.registry import REGISTRY

    _stub_engine(monkeypatch)
    company = Company(canonical_name="Acme Import GmbH",
                      domain="acme.example", tier=1)
    session.add(company)
    session.flush()
    pub = ContactPoint(owner_type="company", owner_id=company.id,
                       kind="email", value="a@acme.example",
                       verified_status="published", confidence=0.7)
    session.add(pub)
    session.commit()

    calls = {"n": 0}

    def fake_check(email, **kw):
        calls["n"] += 1
        return {"checked": 1, "exists_on": [], "rate_limited": 0,
                "missing_package": False, "errors": 0}

    monkeypatch.setattr(enrich_mod, "_holehe_check", fake_check)
    REGISTRY["ENRICH_DEEP"](session, type(
        "I", (), {"entity_id": company.id, "payload": {},
                  "job_type": "ENRICH_DEEP"})())
    assert calls["n"] == 0
    assert pub.verified_status == "published"


def test_the_sweep_is_bounded_by_emails_per_run(session, monkeypatch):
    """The config's emails_per_run caps the sweep (holehe costs ~120
    requests per email - the bound is a budget guard, not a cap on
    what a single email's check does)."""
    import buyerintel.pipeline.jobs.enrich as enrich_mod
    from buyerintel.pipeline.registry import REGISTRY

    _stub_engine(monkeypatch)
    company = Company(canonical_name="Acme Import GmbH",
                      domain="acme.example", tier=1)
    session.add(company)
    session.flush()
    for i in range(3):
        session.add(ContactPoint(owner_type="company", owner_id=company.id,
                                 kind="email", value=f"b{i}@acme.example",
                                 verified_status="pattern-guessed",
                                 confidence=0.3))
    session.commit()

    calls = {"emails": []}

    def fake_check(email, **kw):
        calls["emails"].append(email)
        return {"checked": 1, "exists_on": [], "rate_limited": 0,
                "missing_package": False, "errors": 0}

    monkeypatch.setattr(enrich_mod, "_holehe_check", fake_check)
    monkeypatch.setattr(enrich_mod, "_holehe_limit", lambda: 2)
    REGISTRY["ENRICH_DEEP"](session, type(
        "I", (), {"entity_id": company.id, "payload": {},
                  "job_type": "ENRICH_DEEP"})())
    assert len(calls["emails"]) == 2
