"""Database engine, sessions and schema management (spec sections 4, 5)."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

_engine: Engine | None = None
_session_factory: sessionmaker | None = None


def _sqlite_pragmas(dbapi_connection, _record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA busy_timeout=30000")
    cursor.close()


def make_engine(db_url: str) -> Engine:
    """Create an engine. SQLite gets WAL mode and FK enforcement."""
    kwargs: dict = {}
    if db_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        # Ensure the parent directory of a file-based sqlite db exists.
        if ":///" in db_url:
            raw = db_url.split(":///", 1)[1]
            if raw and raw != ":memory:":
                Path(raw).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(db_url, **kwargs)
    if db_url.startswith("sqlite"):
        event.listen(engine, "connect", _sqlite_pragmas)
    return engine


def get_engine(db_url: str | None = None) -> Engine:
    global _engine, _session_factory
    if _engine is None or db_url is not None:
        from buyerintel.config import load_settings

        _engine = make_engine(db_url or load_settings().db_url)
        _session_factory = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def get_session(db_url: str | None = None) -> Session:
    get_engine(db_url)
    assert _session_factory is not None
    return _session_factory()


MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "migrations"
BASELINE_REVISION = "0001_baseline"


def _alembic_config(db_url: str):
    """An Alembic Config without an ini file (04_M9 s4.2)."""
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    # configparser interpolation: a literal % (Windows drive letters arrive
    # percent-encoded, e.g. C%3A%5C...) must be doubled here; get_main_option
    # returns it unescaped again.
    cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))
    return cfg


def current_revision(db_url: str) -> str | None:
    """The revision recorded in the database's ``alembic_version`` table."""
    from alembic.migration import MigrationContext

    engine = make_engine(db_url)
    try:
        with engine.connect() as conn:
            return MigrationContext.configure(conn).get_current_revision()
    finally:
        engine.dispose()


def pending_revisions(db_url: str) -> list[str]:
    """Revisions after the current one, in upgrade order (base to head)."""
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(_alembic_config(db_url))
    ordered = list(script.walk_revisions())   # head -> base
    ordered.reverse()
    current = current_revision(db_url)
    if current is None:
        return [rev.revision for rev in ordered]
    for idx, rev in enumerate(ordered):
        if rev.revision == current:
            return [r.revision for r in ordered[idx + 1:]]
    return [rev.revision for rev in ordered]  # unknown current: assume all pending


def upgrade_head(db_url: str) -> str | None:
    """Bring a database to the head revision and return the resulting revision.

    A database with tables but no ``alembic_version`` (pre-M9, created by the
    old ``create_all``-based ``init_db``) is first stamped at the baseline.
    """
    from alembic import command

    if current_revision(db_url) is None:
        engine = make_engine(db_url)
        try:
            has_tables = bool(inspect(engine).get_table_names())
        finally:
            engine.dispose()
        if has_tables:
            command.stamp(_alembic_config(db_url), BASELINE_REVISION)
    command.upgrade(_alembic_config(db_url), "head")
    return current_revision(db_url)


def init_db(engine: Engine) -> None:
    """Create the schema through migrations (04_M9 s4.2).

    Empty database -> ``upgrade head``; tables without ``alembic_version`` ->
    stamp ``0001_baseline`` then ``upgrade head``; already versioned -> just
    ``upgrade head``. The legacy ``schema_version`` marker is kept untouched.
    """
    url = str(engine.url)
    upgrade_head(url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS schema_version ("
                "version INTEGER NOT NULL, applied_at TEXT NOT NULL "
                "DEFAULT (datetime('now')))"
            )
        )
        row = conn.execute(text("SELECT MAX(version) FROM schema_version")).scalar()
        if row is None:
            conn.execute(text("INSERT INTO schema_version (version) VALUES (1)"))


def backup_database(db_url: str, *, backups_dir: Path | None = None,
                    keep: int = 14) -> Path:
    """Copy the sqlite database into ``backups_dir/YYYYMMDD-HHMM.db``.

    Uses ``sqlite3.Connection.backup`` (a consistent snapshot, WAL included)
    and keeps only the newest ``keep`` files (04_M9 s10.4). Re-running within
    the same minute overwrites that minute's file. SQLite only.
    """
    import sqlite3

    from buyerintel.config import DATA_DIR
    from buyerintel.timeutil import to_local, utcnow

    if not db_url.startswith("sqlite"):
        raise ValueError("backup_database supports sqlite databases only")
    source_path = Path(db_url.removeprefix("sqlite:///"))
    target_dir = Path(backups_dir) if backups_dir is not None else DATA_DIR / "backups"
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = to_local(utcnow()).strftime("%Y%m%d-%H%M")
    target = target_dir / f"{stamp}.db"

    source = sqlite3.connect(str(source_path))
    try:
        destination = sqlite3.connect(str(target))
        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()

    # Name order is chronological (YYYYMMDD-HHMM); prune the oldest.
    backups = sorted(target_dir.glob("*.db"))
    for old in backups[:-keep] if len(backups) > keep else []:
        old.unlink()
    return target


def reset_engine() -> None:
    """Forget cached engine/session (used by tests)."""
    global _engine, _session_factory
    _engine = None
    _session_factory = None
