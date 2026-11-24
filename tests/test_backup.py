"""Backup tests (04_M9 s10.4, task M9.0.7).

`backup_database` copies the sqlite file with `sqlite3.Connection.backup`
into YYYYMMDD-HHMM.db and keeps only the newest 14 files. The copy must open
and contain exactly the same tables as the source.
"""
from __future__ import annotations

import sqlite3

from buyerintel.db.engine import backup_database, init_db, make_engine


def _tables(path) -> set[str]:
    con = sqlite3.connect(str(path))
    try:
        rows = con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    finally:
        con.close()
    return {name for (name,) in rows}


def test_backup_opens_and_has_the_same_tables(tmp_path):
    url = f"sqlite:///{tmp_path / 'src.db'}"
    engine = make_engine(url)
    init_db(engine)
    from sqlalchemy.orm import sessionmaker

    session = sessionmaker(bind=engine)()
    from buyerintel.db.models import Company

    session.add(Company(canonical_name="Backup Co"))
    session.commit()
    source_tables = _tables(tmp_path / "src.db")
    session.close()
    engine.dispose()

    target = backup_database(url, backups_dir=tmp_path / "backups")

    assert target.exists()
    assert target.parent == tmp_path / "backups"
    assert _tables(target) == source_tables


def test_backup_twice_in_a_minute_overwrites_one_file(tmp_path):
    url = f"sqlite:///{tmp_path / 'src.db'}"
    init_db(make_engine(url))
    first = backup_database(url, backups_dir=tmp_path / "backups")
    second = backup_database(url, backups_dir=tmp_path / "backups")
    assert first == second                      # same minute -> same name
    backups = sorted((tmp_path / "backups").glob("*.db"))
    assert backups == [first]
    assert _tables(first)                       # still opens without error


def test_backup_keeps_the_newest_14(tmp_path):
    url = f"sqlite:///{tmp_path / 'src.db'}"
    init_db(make_engine(url))
    backups_dir = tmp_path / "backups"
    backups_dir.mkdir()
    for i in range(1, 17):                      # 16 old files, oldest first
        (backups_dir / f"20000101-{i:04d}.db").write_bytes(b"")

    backup_database(url, backups_dir=backups_dir)

    kept = sorted(p.name for p in backups_dir.glob("*.db"))
    assert len(kept) == 14
    assert "20000101-0001.db" not in kept and "20000101-0002.db" not in kept
    assert kept[-1].startswith("20")            # the fresh backup survived


def test_backup_cli_command(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    import buyerintel.db.engine as db_engine
    from buyerintel.cli import app

    url = f"sqlite:///{tmp_path / 'cli.db'}"
    init_db(make_engine(url))
    monkeypatch.setenv("BUYERINTEL_DB_URL", url)
    monkeypatch.setattr(db_engine, "_engine", None)
    monkeypatch.setattr(db_engine, "_session_factory", None)
    monkeypatch.setattr("buyerintel.config.DATA_DIR", tmp_path / "data")

    result = CliRunner().invoke(app, ["backup"])
    assert result.exit_code == 0, result.output
    backups = list((tmp_path / "data" / "backups").glob("*.db"))
    assert len(backups) == 1
    assert _tables(backups[0])
    assert "backup written" in result.output
