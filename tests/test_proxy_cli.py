"""PROXY CLI + JOBS + SCHEDULER tests (05_M10 sections 7.1/7.2/13 + 13.2,
task M10.2.5 - tests BEFORE the code).

CLI (section 13.1's table): `proxy-import FILE`, `proxy-list`,
`proxy-test [--all] [--id N]`, `proxy-remove ID`.

Jobs (section 13.2): `PROXY_HEALTH` (the check sweep) and
`PROXY_REFRESH` (re-read files, sync gateways, fetch + validate the
public lists daily, capped at max_pool).

Scheduler tasks (section 13.2, only enqueue per 04_M9 6.4):
`proxy_health` every health.interval_s (300s = */5), `proxy_refresh`
daily.

THE ACCEPTANCE: CliRunner tests; importing the same file twice creates
no duplicates (url_hash upsert). A7: no test touches the network - the
public fetch and the health check are monkeypatched.
"""
from __future__ import annotations

import pytest
from typer.testing import CliRunner

from buyerintel.cli import app

runner = CliRunner()

PROXIES_TXT = """\
# config/proxies.txt
http://bob:s3cret-pw@10.2.0.1:8080 country=DE kind=datacenter
http://10.2.0.2:3128
not a proxy line
socks5://10.2.0.3:1080 country=US
"""

PUBLIC_TEXT = "10.3.0.1:80\n10.3.0.2:80\nbad-line\n10.3.0.3:3128\n"


@pytest.fixture()
def proxies_file(tmp_path):
    p = tmp_path / "proxies.txt"
    p.write_bytes(PROXIES_TXT.replace("\r\n", "\n").encode("utf-8"))
    return str(p)


def _db():
    from buyerintel.db.engine import get_session

    return get_session()


def _import(file_path: str):
    return runner.invoke(app, ["proxy-import", file_path])


# ------------------------------------------------------------------- import

def test_proxy_import_is_idempotent_no_duplicates(session_db, proxies_file):
    """THE ACCEPTANCE: importing the same file twice creates no
    duplicates (url_hash upsert)."""
    result = _import(proxies_file)
    assert result.exit_code == 0, result.output
    s = _db()
    from buyerintel.db.models import Proxy

    rows = s.query(Proxy).all()
    assert len(rows) == 3                    # the garbage line is rejected
    assert all(r.source == "file" for r in rows)
    # the second import: same 3 rows, nothing added
    result = _import(proxies_file)
    assert result.exit_code == 0, result.output
    assert len(s.query(Proxy).all()) == 3
    assert "added=0" in result.output        # the second run adds nothing


def test_proxy_import_never_echoes_credentials(session_db, proxies_file):
    result = _import(proxies_file)
    assert result.exit_code == 0, result.output
    assert "s3cret-pw" not in result.output
    assert "bob" not in result.output


def test_proxy_import_missing_file_fails_cleanly(session_db, tmp_path):
    result = _import(str(tmp_path / "nope.txt"))
    assert result.exit_code != 0


# --------------------------------------------------------------------- list

def test_proxy_list_shows_masked_rows_and_statuses(session_db, proxies_file):
    assert _import(proxies_file).exit_code == 0
    result = runner.invoke(app, ["proxy-list"])
    assert result.exit_code == 0, result.output
    assert "10.2.0.1:8080" in result.output   # the masked display
    assert "10.2.0.2:3128" in result.output
    assert "s3cret-pw" not in result.output   # never the credential
    assert "DE" in result.output and "US" in result.output
    assert "active" in result.output


# --------------------------------------------------------------------- test

class _Fake204:
    status_code = 204


@pytest.fixture()
def fake_health(monkeypatch):
    """The health check's transport is replaced - no test touches the
    network (A7); the proxy argument is still captured."""
    seen: dict = {}

    def _fake_get(url, *, proxy, timeout):
        seen["url"] = url
        seen["proxy"] = proxy
        seen["timeout"] = timeout
        return _Fake204()

    monkeypatch.setattr("buyerintel.access.proxy_health._http_get", _fake_get)
    return seen


def test_proxy_test_checks_one_id(session_db, proxies_file, fake_health):
    assert _import(proxies_file).exit_code == 0
    s = _db()
    from buyerintel.db.models import Proxy

    pid = s.query(Proxy).first().id
    result = runner.invoke(app, ["proxy-test", "--id", str(pid)])
    assert result.exit_code == 0, result.output
    assert "ok" in result.output
    session_row = s.query(Proxy).filter_by(id=pid).one()
    assert session_row.last_checked is not None
    assert fake_health["timeout"] == 15      # access.yaml health.timeout_s


def test_proxy_test_default_and_all_sweep(session_db, proxies_file,
                                          fake_health):
    assert _import(proxies_file).exit_code == 0
    result = runner.invoke(app, ["proxy-test", "--all"])
    assert result.exit_code == 0, result.output
    assert "checked=3" in result.output
    # no flags behaves like --all (the useful default; logged in DECISIONS)
    result = runner.invoke(app, ["proxy-test"])
    assert result.exit_code == 0, result.output
    assert "checked=3" in result.output


def test_proxy_test_unknown_id_fails_cleanly(session_db):
    result = runner.invoke(app, ["proxy-test", "--id", "999999"])
    assert result.exit_code != 0


# ------------------------------------------------------------------- remove

def test_proxy_remove_deletes_the_row(session_db, proxies_file):
    assert _import(proxies_file).exit_code == 0
    s = _db()
    from buyerintel.db.models import Proxy, ProxyHostState

    row = s.query(Proxy).first()
    pid = row.id
    s.add(ProxyHostState(proxy_id=pid, host="h1.example"))
    s.commit()
    result = runner.invoke(app, ["proxy-remove", str(pid)])
    assert result.exit_code == 0, result.output
    assert s.query(Proxy).filter_by(id=pid).one_or_none() is None
    assert s.query(ProxyHostState).filter_by(proxy_id=pid).one_or_none() is None
    result = runner.invoke(app, ["proxy-remove", "999999"])
    assert result.exit_code != 0


# --------------------------------------------------------------- the jobs

@pytest.fixture()
def access_jobs():
    """Import the jobs module - registers PROXY_HEALTH / PROXY_REFRESH."""
    import buyerintel.pipeline.jobs.access  # noqa: F401
    from buyerintel.pipeline.registry import REGISTRY

    return REGISTRY


def test_proxy_health_job_checks_the_pool(session_db, proxies_file,
                                          fake_health, access_jobs):
    from buyerintel.db.models import WorkItem
    from buyerintel.pipeline.queue import enqueue
    from buyerintel.pipeline.worker import JobOutcome

    assert _import(proxies_file).exit_code == 0
    s = _db()
    enqueue(s, "PROXY_HEALTH", payload={})
    s.commit()
    item = s.query(WorkItem).filter_by(job_type="PROXY_HEALTH").one()
    outcome = access_jobs["PROXY_HEALTH"](s, item)
    assert isinstance(outcome, JobOutcome)
    assert outcome.result["checked"] == 3
    assert outcome.result["ok"] == 3


def test_proxy_refresh_job_resyncs_everything(session_db, tmp_path,
                                              monkeypatch, access_jobs):
    """7.1's daily refresh: re-read the files, sync the gateways, fetch +
    validate the public lists (capped at max_pool). The fetch is
    monkeypatched - no test touches the network (A7)."""
    from buyerintel.access.config import AccessConfig
    from buyerintel.db.models import Proxy
    from buyerintel.pipeline.queue import enqueue

    file_path = tmp_path / "proxies.txt"
    file_path.write_bytes(PROXIES_TXT.replace("\r\n", "\n").encode("utf-8"))

    cfg = AccessConfig(proxies={
        "files": [str(file_path)],
        "gateways": [{"name": "gw1", "url": "http://gwuser:gwpw@10.4.0.1:9000",
                      "country": "ANY"}],
        "public_sources": {"enabled": True, "urls": ["http://stub.invalid/list"],
                           "max_pool": 200},
    })
    monkeypatch.setattr("buyerintel.pipeline.jobs.access.load_access_config",
                        lambda: cfg)
    monkeypatch.setattr(
        "buyerintel.pipeline.jobs.access._fetch_public_text",
        lambda url: PUBLIC_TEXT)

    s = _db()
    item_id = enqueue(s, "PROXY_REFRESH", payload={})
    s.commit()
    from buyerintel.db.models import WorkItem

    outcome = access_jobs["PROXY_REFRESH"](s, s.get(WorkItem, item_id))
    rows = s.query(Proxy).all()
    # 3 file + 1 gateway + 3 public (the bad line is rejected)
    assert sum(1 for r in rows if r.source == "file") == 3
    assert sum(1 for r in rows if r.source == "gateway") == 1
    assert sum(1 for r in rows if r.source == "public") == 3
    assert outcome.result["public_added"] == 3
    # the second run: no duplicates
    item_id = enqueue(s, "PROXY_REFRESH", payload={})
    s.commit()
    access_jobs["PROXY_REFRESH"](s, s.get(WorkItem, item_id))
    # OWNER OVERRIDE 2026-12-04: the refresh now also syncs the Tor
    # client fallback row (kind='tor'; unreachable in tests -> dead,
    # honest) - 7 pool rows + the 1 tor row
    rows = s.query(Proxy).all()
    assert len(rows) == 8
    tor_row = [r for r in rows if r.source == "tor"]
    assert len(tor_row) == 1 and tor_row[0].kind == "tor"


def test_proxy_refresh_job_public_disabled_and_max_pool(session_db, tmp_path,
                                                        monkeypatch,
                                                        access_jobs):
    """public_sources.enabled: false fetches nothing; a smaller max_pool
    caps the entries (7.1)."""
    from buyerintel.access.config import AccessConfig
    from buyerintel.db.models import Proxy, WorkItem
    from buyerintel.pipeline.queue import enqueue

    cfg = AccessConfig(proxies={
        "public_sources": {"enabled": False, "urls": ["http://stub.invalid/x"],
                           "max_pool": 2},
    })
    monkeypatch.setattr("buyerintel.pipeline.jobs.access.load_access_config",
                        lambda: cfg)
    fetched: list[str] = []
    monkeypatch.setattr(
        "buyerintel.pipeline.jobs.access._fetch_public_text",
        lambda url: fetched.append(url) or PUBLIC_TEXT)
    s = _db()
    item_id = enqueue(s, "PROXY_REFRESH", payload={})
    s.commit()
    access_jobs["PROXY_REFRESH"](s, s.get(WorkItem, item_id))
    assert fetched == []                     # disabled -> nothing fetched
    assert s.query(Proxy).filter_by(source="public").count() == 0
    # enabled with max_pool=2: only 2 of the 3 parsed entries land
    cfg.proxies.public_sources.enabled = True
    item_id = enqueue(s, "PROXY_REFRESH", payload={})
    s.commit()
    access_jobs["PROXY_REFRESH"](s, s.get(WorkItem, item_id))
    assert s.query(Proxy).filter_by(source="public").count() == 2


# --------------------------------------------------------- scheduler tasks

def test_scheduler_tasks_enqueue_the_jobs(session_db):
    """13.2: scheduler tasks ONLY enqueue (04_M9 6.4). proxy_health every
    health.interval_s, proxy_refresh daily; the dedupe keys keep a
    queued-but-unclaimed job from being duplicated."""
    from buyerintel.db.models import WorkItem
    from buyerintel.sched.tasks import TASKS

    s = _db()
    summary = TASKS["proxy_health"](s)
    s.commit()
    assert "enqueued" in summary
    first = s.query(WorkItem).filter_by(job_type="PROXY_HEALTH").one()
    assert first.status == "queued" and first.dedupe_key == "PROXY_HEALTH"
    # a second run while the first is still queued: NOT enqueued again
    summary = TASKS["proxy_health"](s)
    s.commit()
    assert "skipped" in summary or "enqueued=0" in summary
    assert s.query(WorkItem).filter_by(job_type="PROXY_HEALTH").count() == 1

    summary = TASKS["proxy_refresh"](s)
    s.commit()
    assert "enqueued" in summary
    assert s.query(WorkItem).filter_by(job_type="PROXY_REFRESH").count() == 1


def test_schedules_yaml_declares_the_two_tasks():
    """13.2: `proxy_health` every health.interval_s (300s = the */5 cron),
    `proxy_refresh` daily."""
    from buyerintel.config import load_yaml

    jobs = {j["id"]: j for j in load_yaml("schedules.yaml").get("jobs", [])}
    assert "proxy_health" in jobs and "proxy_refresh" in jobs
    assert jobs["proxy_health"]["task"] == "proxy_health"
    assert jobs["proxy_health"]["cron"] == "*/5 * * * *"
    assert jobs["proxy_refresh"]["task"] == "proxy_refresh"
    assert jobs["proxy_refresh"]["cron"] == "0 5 * * *"


def test_jobs_list_shows_the_new_system_jobs():
    result = runner.invoke(app, ["jobs"])
    assert result.exit_code == 0
    assert "proxy_health" in result.output
    assert "proxy_refresh" in result.output


def test_no_test_touches_the_network():
    """A7: the public fetch lives in the JOB (monkeypatched in tests), the
    health transport is patched - assert the CLI's proxy-import path never
    imports a network client at call time (the file read is local)."""
    import inspect

    from buyerintel.access.proxies import read_proxy_file

    source = inspect.getsource(read_proxy_file)
    assert "httpx" not in source and "urllib" not in source
