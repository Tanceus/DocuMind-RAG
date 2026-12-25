"""Small PostgreSQL schema changes, applied at startup, each with a rollback.

New tables come from the models. A change to an existing table needs an entry here.
Each entry only adds nullable or generated data, so existing rows stay valid.
"""

import logging

from sqlalchemy import Connection, text

logger = logging.getLogger("documind")

_LOCK_ID = 7_201_544  # Any fixed number: it makes parallel startups wait for each other.

# (name, statements to apply, statements to undo)
MIGRATIONS: list[tuple[str, list[str], list[str]]] = [
    (
        "0001_chunk_sections",
        [
            "ALTER TABLE chunks ADD COLUMN IF NOT EXISTS title TEXT",
            "ALTER TABLE chunks ADD COLUMN IF NOT EXISTS heading_path TEXT",
            "ALTER TABLE chunks ADD COLUMN IF NOT EXISTS section_url TEXT",
        ],
        [
            "ALTER TABLE chunks DROP COLUMN IF EXISTS section_url",
            "ALTER TABLE chunks DROP COLUMN IF EXISTS heading_path",
            "ALTER TABLE chunks DROP COLUMN IF EXISTS title",
        ],
    ),
    (
        "0002_chunk_search_vector",
        [
            # PostgreSQL fills this in for old and new rows. Splitting on punctuation
            # makes "response_model" and "main.py" match the same way in both texts.
            """ALTER TABLE chunks ADD COLUMN IF NOT EXISTS search_vector tsvector GENERATED ALWAYS AS (
                setweight(to_tsvector('english', regexp_replace(coalesce(heading_path, ''), '[^[:alnum:]]+', ' ', 'g')), 'A')
                || setweight(to_tsvector('english', regexp_replace(content, '[^[:alnum:]]+', ' ', 'g')), 'B')
            ) STORED""",
            "CREATE INDEX IF NOT EXISTS ix_chunks_search_vector ON chunks USING gin (search_vector)",
        ],
        [
            "DROP INDEX IF EXISTS ix_chunks_search_vector",
            "ALTER TABLE chunks DROP COLUMN IF EXISTS search_vector",
        ],
    ),
]


def applied(connection: Connection) -> list[str]:
    connection.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": _LOCK_ID})
    connection.execute(
        text("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT now())")
    )
    return list(connection.scalars(text("SELECT name FROM schema_migrations ORDER BY name")))


def upgrade(connection: Connection) -> list[str]:
    done = applied(connection)
    changed = []
    # Give up instead of blocking the whole app if another session holds the table.
    connection.execute(text("SET LOCAL lock_timeout = '10s'"))
    for name, up, _ in MIGRATIONS:
        if name not in done:
            for statement in up:
                connection.execute(text(statement))
            connection.execute(text("INSERT INTO schema_migrations (name) VALUES (:name)"), {"name": name})
            logger.info("applied migration %s", name)
            changed.append(name)
    return changed


def downgrade(connection: Connection, target: str) -> list[str]:
    """Undo the target migration and every later one."""
    names = [name for name, _, _ in MIGRATIONS]
    if target not in names:
        raise ValueError(f"unknown migration {target!r}. Choose one of: {', '.join(names)}")
    done = applied(connection)
    connection.execute(text("SET LOCAL lock_timeout = '10s'"))
    changed = []
    for name, _, down in reversed(MIGRATIONS[names.index(target) :]):
        if name in done:
            for statement in down:
                connection.execute(text(statement))
            connection.execute(text("DELETE FROM schema_migrations WHERE name = :name"), {"name": name})
            changed.append(name)
    return changed
