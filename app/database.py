import sqlite3
import time
from collections.abc import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from pgvector.sqlalchemy import Vector

from app.config import get_settings
from app.migrations import upgrade

logger_name = "documind"


class Base(DeclarativeBase):
    pass


@compiles(Vector, "sqlite")
def _compile_vector_sqlite(type_, compiler, **kwargs):
    return "TEXT"


def build_engine(url: str):
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, connect_args=connect_args, pool_pre_ping=True)


engine = build_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


@event.listens_for(engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    from app.models.tables import Chunk, Conversation, Document, Message, User  # noqa: F401

    if engine.dialect.name == "postgresql":
        with engine.begin() as connection:
            connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=engine)
    if engine.dialect.name == "postgresql":
        with engine.begin() as connection:
            upgrade(connection)


def init_db_with_retry(attempts: int = 10, delay_seconds: float = 2.0) -> None:
    import logging

    logger = logging.getLogger(logger_name)
    tries = attempts if get_settings().database_url.startswith("postgresql") else 1
    last_error: Exception | None = None
    for attempt in range(1, tries + 1):
        try:
            init_db()
            return
        except Exception as exc:
            last_error = exc
            logger.warning("database init failed (%s/%s): %s", attempt, tries, exc)
            if attempt < tries:
                time.sleep(delay_seconds)
    raise RuntimeError("could not initialize the database") from last_error
