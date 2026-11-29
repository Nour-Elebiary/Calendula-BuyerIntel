from __future__ import annotations

import pytest
from sqlalchemy.orm import sessionmaker

from buyerintel.db.audit import install_audit
from buyerintel.db.engine import init_db, make_engine


@pytest.fixture()
def engine(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    init_db(engine)
    return engine


@pytest.fixture()
def session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture()
def session(session_factory):
    s = session_factory()
    install_audit(type(s))
    s.info["audit_source"] = "test"
    yield s
    s.rollback()
    s.close()


@pytest.fixture()
def session_db(tmp_path, monkeypatch):
    """A fresh settings-DB for modules that open their own sessions
    (ui.session/ui.actions/ui.queries - the repo's cli_db convention):
    BUYERINTEL_DB_URL points at a tmp sqlite, the engine globals are
    reset, the schema is created."""
    import buyerintel.db.engine as db_engine

    url = f"sqlite:///{tmp_path / 'session_db.db'}"
    monkeypatch.setenv("BUYERINTEL_DB_URL", url)
    monkeypatch.setattr(db_engine, "_engine", None)
    monkeypatch.setattr(db_engine, "_session_factory", None)
    init_db(db_engine.get_engine(url))
    return url
