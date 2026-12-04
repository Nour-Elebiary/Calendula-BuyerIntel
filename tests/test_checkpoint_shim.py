"""The enrich_checkpoint compatibility shim (04_M9 s4.3 + task M9.4.4).

The pipeline jobs write `company_stage`; the shim keeps the old
`enrich_checkpoint` row updated so the coverage meters (`coverage()`,
`buyerintel enrich-status`) stay correct. Semantics:
- the deepest DONE stage wins (light->s2, score->s1, deep->s6,
  people->s5, paid->s7);
- pending/skipped/failed stages never advance it;
- the stage never moves backward (a CLI-era checkpoint may be deeper);
- no checkpoint row is created until at least one stage is done.
"""

from __future__ import annotations

from sqlalchemy import select

import buyerintel.pipeline.jobs  # noqa: F401 - register handlers
from buyerintel.db.models import Company, EnrichCheckpoint
from buyerintel.enrich.engine import coverage, mark_stage, sync_checkpoint


def _checkpoint(session, company_id: int) -> EnrichCheckpoint | None:
    return session.scalar(select(EnrichCheckpoint).where(EnrichCheckpoint.company_id == company_id))


def test_shim_writes_the_deepest_done_stage(session):
    company = Company(canonical_name="Herbhandel GmbH", tier=2)
    session.add(company)
    session.commit()

    mark_stage(session, company.id, "light", "done", detail={"s1": {"prescore": 4}})
    cp = _checkpoint(session, company.id)
    assert cp is not None and cp.stage == "s2" and cp.status == "done"

    mark_stage(session, company.id, "deep", "done", detail={})
    assert _checkpoint(session, company.id).stage == "s6"

    mark_stage(session, company.id, "people", "done", detail={})
    assert _checkpoint(session, company.id).stage == "s6"  # deepest wins

    mark_stage(session, company.id, "paid", "done", detail={})
    cp = _checkpoint(session, company.id)
    assert cp.stage == "s7"
    # the old detail keys survive; the stage statuses are recorded
    assert cp.detail["company_stage"]["light"] == "done"
    assert cp.detail["company_stage"]["paid"] == "done"


def test_shim_ignores_pending_and_skipped_stages(session):
    company = Company(canonical_name="Thin Co", tier=3)
    session.add(company)
    session.commit()

    mark_stage(session, company.id, "people", "skipped", detail={"reason": "tier 3"})
    assert _checkpoint(session, company.id) is None

    mark_stage(session, company.id, "light", "done", detail={})
    mark_stage(session, company.id, "deep", "failed", detail={})
    assert _checkpoint(session, company.id).stage == "s2"


def test_shim_never_moves_the_stage_backward(session):
    company = Company(canonical_name="CLI Era Co", tier=1)
    session.add(company)
    session.commit()
    # a CLI-era checkpoint ran deeper than the new stages recorded so far
    session.add(
        EnrichCheckpoint(company_id=company.id, stage="s7", status="done", detail={"pages": 9})
    )
    session.commit()

    mark_stage(session, company.id, "light", "done", detail={})
    cp = _checkpoint(session, company.id)
    assert cp.stage == "s7"  # kept
    assert cp.detail["company_stage"]["light"] == "done"  # annotated


def test_shim_promotes_the_crawl_pages_for_liveness(session):
    """The pipeline path's crawl detail lives in the light stage's s2
    detail; the shim promotes the pages count to the checkpoint's
    top-level 'pages' key - the one rules.liveness reads. Without it a
    reachable, social-less company site was 'defunct'-excluded (the
    gap flagged in M10.9.4's DECISIONS row)."""
    from buyerintel.score import rules as score_rules

    company = Company(canonical_name="Bare Site Co", domain="bare.example")
    session.add(company)
    session.commit()
    mark_stage(session, company.id, "light", "done",
               detail={"s2": {"tags": [], "pages": 2}})
    cp = _checkpoint(session, company.id)
    assert cp.detail["pages"] == 2

    ctx = score_rules.load_context()
    result = score_rules.liveness(session, company, ctx)
    assert result.verdict == "pass"     # crawled - no socials needed


def test_shim_does_not_create_a_checkpoint_without_done_stages(session):
    company = Company(canonical_name="Pending Co")
    session.add(company)
    session.commit()
    sync_checkpoint(session, company.id)
    assert _checkpoint(session, company.id) is None


def test_coverage_counts_shim_written_checkpoints(session):
    enriched = Company(canonical_name="Enriched Co", tier=2)
    untouched = Company(canonical_name="Untouched Co", tier=2)
    session.add_all([enriched, untouched])
    session.commit()
    mark_stage(session, enriched.id, "light", "done", detail={})

    rows = {r["tier"]: r for r in coverage(session)}
    assert rows[2]["total"] == 2
    assert rows[2]["enriched"] == 1  # only light done
    assert rows[2]["coverage"] == 0.5


def test_jobs_keep_the_checkpoint_updated(session, monkeypatch):
    from buyerintel.enrich.fetch import BlockedError, FetchLadder, FetchResult
    from buyerintel.pipeline.registry import REGISTRY

    company = Company(canonical_name="Herbhandel GmbH", domain="herbhandel.example", country="DEU")
    session.add(company)
    session.commit()

    def fake_fetch(self, url):
        if url.rstrip("/") == "https://herbhandel.example":
            return FetchResult(url=url, html="<html><title>x</title></html>", rung=1)
        raise BlockedError(1, "404")

    monkeypatch.setattr(FetchLadder, "fetch", fake_fetch)
    import buyerintel.pipeline.jobs.enrich as enrich_mod
    from buyerintel.enrich.engine import EnrichEngine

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
    monkeypatch.setattr(
        enrich_mod,
        "_make_engine",
        lambda s: EnrichEngine(s, llm=None, search=None, config=ENGINE_CFG),
    )

    REGISTRY["ENRICH_LIGHT"](
        session,
        type("I", (), {"entity_id": company.id, "payload": {}, "job_type": "ENRICH_LIGHT"})(),
    )
    session.flush()

    cp = _checkpoint(session, company.id)
    assert cp is not None and cp.stage == "s2" and cp.status == "done"
    # the crawl's page count reached the checkpoint detail (the
    # liveness rule's key) - M10.9.4's flagged gap, fixed
    assert cp.detail["pages"] >= 1
