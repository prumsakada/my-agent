"""Database engine and session factory management."""

from collections.abc import Generator
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.database.base import Base


def _ensure_sqlite_parent_dir(database_url: str) -> None:
    """Create parent directory for local SQLite file URLs if needed."""
    prefix = "sqlite+pysqlite:///"
    if database_url.startswith(prefix):
        raw_path = database_url[len(prefix) :]
        if raw_path and raw_path != ":memory:":
            Path(raw_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)


def create_db_engine(settings: Settings | None = None) -> Engine:
    """Create a configured SQLAlchemy engine."""
    cfg = settings or get_settings()
    _ensure_sqlite_parent_dir(cfg.database_url)

    connect_args: dict[str, object] = {}
    if cfg.database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False

    engine = create_engine(
        cfg.database_url,
        pool_pre_ping=True,
        connect_args=connect_args,
    )

    if cfg.database_url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_connection: object, _record: object) -> None:
            cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a SQLAlchemy sessionmaker bound to the engine."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db_schema(engine: Engine) -> None:
    """Initialize schema directly (mainly for tests or local SQLite bootstrap)."""
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=engine)


def get_db_session(session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    """Yield a transactional database session."""
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
