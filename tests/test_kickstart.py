"""`buyerintel pipeline-kickstart` (04_M9 s4.4 + s6.4, task M9.4.6).

The post-migration kickstart: enqueues ENRICH_LIGHT / SCORE / PEOPLE for
every company with pending company_stage rows (delegates to the
pipeline_sweep task). THE ACCEPTANCE: on a seeded database containing
the deadlock case (a scored Tier 1 company whose people stage is still
pending - the old design could never re-enqueue it), kickstart then
`work` until empty creates people for the Tier 1 company.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from typer.testing import CliRunner

import buyerintel.db.engine as db_engine
from buyerintel.cli import app
from buyerintel.db.engine import get_engine, init_db
from buyerintel.db.models import Company, CompanyStage, Person, WorkItem

runner = CliRunner()

ENGINE_CFG = {
    "stages": {"prescore_threshold": 3.0},
    "crawl": {"discover_paths": [""], "max_pages": 3},
    "tags": {},
    "people": {},
    "ladder": {
        "rung2_scrapling_stealth": False,
        "rung3_scrapling_dynamic": False,
        "rung4_botasaurus": False,
        "rung5_flaresolverr": False,
        "rung6_captcha": False,
    },
}

PAGE = "<html><head><title>Herbhandel X GmbH</title></head><body><p>herbs</p></body></html>"


@pytest.fixture()
def cli_db(tmp_path, monkeypatch):
    """A fresh settings-DB for CliRunner invocations (repo convention)."""
    url = f"sqlite:///{tmp_path / 'kickstart.db'}"
    monkeypatch.setenv("BUYERINTEL_DB_URL", url)
    monkeypatch.setattr(db_engine, "_engine", None)
    monkeypatch.setattr(db_engine, "_session_factory", None)
    init_db(get_engine(url))
    return url


def _stage_rows(session, company_id: int, **statuses):
    for stage in ("light", "score", "deep", "people", "paid"):
        session.add(
            CompanyStage(company_id=company_id, stage=stage, status=statuses.get(stage, "pending"))
        )
    session.flush()


def _items(session, job_type: str | None = None):
    q = select(WorkItem)
    rows = session.scalars(q).all()
    return [i for i in rows if job_type is None or i.job_type == job_type]


def _patch_fetch(monkeypatch):
    from buyerintel.enrich.fetch import BlockedError, FetchLadder, FetchResult

    def fake_fetch(self, url):
        if url.rstrip("/") == "https://herbhandel-x.example":
            return FetchResult(url=url, html=PAGE, rung=1)
        raise BlockedError(1, "404")

    monkeypatch.setattr(FetchLadder, "fetch", fake_fetch)


# ------------------------------------------------------------ the acceptance


def test_kickstart_then_work_creates_people_for_the_tier1_company(cli_db, monkeypatch):
    """THE ACCEPTANCE: seeded deadlock case -> kickstart -> work until
    empty -> people for the Tier 1 company."""
    _patch_fetch(monkeypatch)

    s = db_engine.get_session()
    # the deadlock case: a SCORED tier-1 company whose people stage never
    # got a job under the old design
    t1 = Company(canonical_name="Kräuter Import AG", tier=1)
    s.add(t1)
    s.flush()
    _stage_rows(s, t1.id, light="done", score="done", deep="done")
    s.add(
        Person(
            company_id=t1.id, full_name="Erika Muster", title="Head of Purchasing", confidence=0.5
        )
    )
    # plus a thin company that still needs its light pass
    thin = Company(
        canonical_name="Herbhandel X GmbH", domain="herbhandel-x.example", country="Germany"
    )
    s.add(thin)
    s.flush()
    _stage_rows(s, thin.id)
    s.commit()
    s.close()

    result = runner.invoke(app, ["pipeline-kickstart"])
    assert result.exit_code == 0, result.output

    s = db_engine.get_session()
    people_items = [i for i in _items(s, "PEOPLE") if i.entity_id == t1.id]
    assert len(people_items) == 1
    assert people_items[0].payload == {"deep": True}  # deep is true for tier 1
    thin_jobs = {i.job_type for i in _items(s) if i.entity_id == thin.id}
    assert thin_jobs == {"ENRICH_LIGHT", "SCORE"}
    s.close()

    # work until empty - the CLI worker registers the real handlers
    result = runner.invoke(app, ["work", "--once"])
    assert result.exit_code == 0, result.output

    s = db_engine.get_session()
    stages = {st.stage: st.status for st in s.query(CompanyStage).filter_by(company_id=t1.id).all()}
    # the PEOPLE job RAN for the tier-1 company (the deadlock is broken)
    assert stages["people"] == "done"
    assert stages["paid"] == "done"  # its tier-1 unlock
    people = s.scalars(select(Person).where(Person.company_id == t1.id)).all()
    assert len(people) >= 1  # people exist
    light_stages = {
        st.stage: st.status for st in s.query(CompanyStage).filter_by(company_id=thin.id).all()
    }
    assert light_stages["light"] == "done"
    queued = [i for i in _items(s) if i.status == "queued"]
    assert queued == []  # drained until empty
    s.close()


# ----------------------------------------------------------------- options


def test_kickstart_limit_option(cli_db, monkeypatch):
    _patch_fetch(monkeypatch)
    s = db_engine.get_session()
    from buyerintel.db.audit import install_audit

    install_audit(type(s))
    s.info["audit_source"] = "test"
    companies = []
    for i in range(4):
        c = Company(canonical_name=f"Kick Co {i}")
        s.add(c)
        companies.append(c)
    s.flush()
    for c in companies:
        _stage_rows(s, c.id)
    s.commit()
    s.close()

    result = runner.invoke(app, ["pipeline-kickstart", "--limit", "2"])
    assert result.exit_code == 0, result.output

    s = db_engine.get_session()
    lights = [i for i in _items(s, "ENRICH_LIGHT")]
    assert len(lights) == 2  # capped at 2 companies
    s.close()


def test_kickstart_skips_companies_without_pending_stages(cli_db, monkeypatch):
    s = db_engine.get_session()
    from buyerintel.db.audit import install_audit

    install_audit(type(s))
    s.info["audit_source"] = "test"
    settled = Company(canonical_name="Settled Co")
    s.add(settled)
    s.flush()
    _stage_rows(s, settled.id, light="done", score="done", deep="done", people="done", paid="done")
    s.commit()
    s.close()

    result = runner.invoke(app, ["pipeline-kickstart"])
    assert result.exit_code == 0, result.output

    s = db_engine.get_session()
    assert _items(s) == []
    s.close()
