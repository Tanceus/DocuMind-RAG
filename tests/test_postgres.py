"""Checks that only a real PostgreSQL with pgvector can prove.

Run with:
    INTEGRATION_DATABASE_URL=postgresql+psycopg://... pytest -m integration

Everything happens in a temporary schema that is dropped afterwards, so existing
tables in the target database are never read or changed.
"""

import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.database import Base
from app.migrations import MIGRATIONS, downgrade, upgrade
from app.models.tables import Chunk, Document, User
from app.services.document_service import ingest_document
from app.services.embedding_service import HashingEmbedder
from app.services.knowledge_base import KNOWLEDGE_BASE_USER_ID, replace_knowledge_base
from app.services.retrieval_service import rank_chunks, retrieve, search
from app.utils.errors import DocuMindError
from eval.support.score import load_chunk_map
from tests.pdf_util import build_simple_pdf

pytestmark = pytest.mark.integration

HANDBOOK = b"""The refund window is 30 days from the purchase date.

The company office is located in Austin, Texas."""


@pytest.fixture()
def pg():
    url = os.environ.get("INTEGRATION_DATABASE_URL")
    if not url:
        pytest.fail("set INTEGRATION_DATABASE_URL to run the integration tests")
    schema = f"documind_test_{uuid.uuid4().hex[:12]}"
    admin = create_engine(url)
    with admin.begin() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema},public"})
    try:
        # checkfirst would find existing tables in public and leave the temporary schema empty.
        Base.metadata.create_all(engine, checkfirst=False)
        with engine.begin() as connection:
            upgrade(connection)
        with sessionmaker(bind=engine, expire_on_commit=False)() as session:
            yield session
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


@pytest.fixture()
def embedder():
    return HashingEmbedder(384)


def _user(pg, email):
    user = User(email=email, password_hash="x")
    pg.add(user)
    pg.commit()
    return user


def test_search_never_returns_another_users_chunks(pg, embedder):
    ada, grace = _user(pg, "ada@example.com"), _user(pg, "grace@example.com")
    ingest_document(pg, embedder, ada.id, "ada.txt", b"The refund window is 10 days.")
    ingest_document(pg, embedder, grace.id, "grace.txt", b"The refund window is 30 days.")
    hits = search(pg, ada.id, embedder.embed(["refund window 30 days"])[0], k=20)
    assert [hit.filename for hit in hits] == ["ada.txt"]


def test_pgvector_ranking_matches_the_python_ranking(pg, embedder):
    ada = _user(pg, "ada@example.com")
    for name, body in {
        "refund.txt": b"The refund window is 30 days.",
        "office.txt": b"The office is in Austin, Texas.",
        "leave.txt": b"Employees receive 15 days of paid leave.",
    }.items():
        ingest_document(pg, embedder, ada.id, name, body)
    query = embedder.embed(["How many days is the refund window?"])[0]
    expected = rank_chunks(pg.scalars(select(Chunk)).all(), query, 3)
    actual = search(pg, ada.id, query, k=3)
    assert [hit.filename for hit in actual] == [chunk.filename for _, chunk in expected]
    assert [hit.score for hit in actual] == pytest.approx([score for score, _ in expected], abs=1e-5)


def test_pdf_text_with_nul_bytes_can_be_stored(pg, embedder):
    ada = _user(pg, "ada@example.com")
    payload = build_simple_pdf("Refund 30 days").replace(b"Refund 30", b"Refund\x0030")
    document = ingest_document(pg, embedder, ada.id, "nul.pdf", payload)
    assert document.chunk_count == 1


def test_deleting_a_document_deletes_its_chunks(pg, embedder):
    ada = _user(pg, "ada@example.com")
    document = ingest_document(pg, embedder, ada.id, "handbook.txt", HANDBOOK)
    assert pg.scalar(select(func.count()).select_from(Chunk)) == document.chunk_count
    pg.execute(Document.__table__.delete().where(Document.id == document.id))
    pg.commit()
    assert pg.scalar(select(func.count()).select_from(Chunk)) == 0


def test_parallel_uploads_cannot_pass_the_document_limit(pg, embedder, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_documents_per_user", 1)
    ada = _user(pg, "ada@example.com")
    both_past_the_first_check = threading.Barrier(2, timeout=20)

    class SlowEmbedder:
        def embed(self, texts):
            both_past_the_first_check.wait()
            return embedder.embed(texts)

    def upload(name):
        with sessionmaker(bind=pg.get_bind(), expire_on_commit=False)() as session:
            try:
                ingest_document(session, SlowEmbedder(), ada.id, name, b"The refund window is 30 days.")
                return 201
            except DocuMindError as exc:
                return exc.status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(upload, ["a.txt", "b.txt"])) == [201, 409]


def test_shared_pages_are_searchable_but_hidden_from_users(pg, embedder):
    user = User(email="reader@example.com", password_hash="x")
    pg.add(user)
    pg.commit()
    page = "# CORS { #cors }\n\nUse CORSMiddleware to allow a frontend origin."
    assert replace_knowledge_base(pg, embedder, {"tutorial/cors.md": page}) == (1, 1)
    assert replace_knowledge_base(pg, embedder, {"tutorial/cors.md": page}) == (1, 1)
    vector = embedder.embed(["CORSMiddleware frontend origin"])[0]
    assert [hit.filename for hit in search(pg, KNOWLEDGE_BASE_USER_ID, vector, 10)] == ["tutorial/cors.md"]
    assert search(pg, user.id, vector, 10) == []
    assert load_chunk_map(pg, {"tutorial/cors.md": page}) == {("tutorial/cors.md", 0): {"tutorial/cors.md#cors"}}


def test_migrations_keep_old_rows_and_can_be_undone(pg, embedder):
    user = User(email="old@example.com", password_hash="x")
    pg.add(user)
    pg.commit()
    ingest_document(pg, embedder, user.id, "handbook.txt", HANDBOOK)
    first = MIGRATIONS[0][0]

    def state():
        columns = pg.execute(text("SELECT * FROM chunks LIMIT 0")).keys()
        rows = pg.execute(text("SELECT content, embedding::text FROM chunks ORDER BY id")).all()
        return set(columns), rows

    new_columns, rows = state()
    pg.commit()
    connection = pg.connection()
    assert downgrade(connection, first)
    old_columns, old_rows = state()
    assert {"title", "heading_path", "section_url", "search_vector"} <= new_columns - old_columns
    assert old_rows == rows
    assert downgrade(connection, first) == []

    assert upgrade(connection) == [name for name, _, _ in MIGRATIONS]
    assert upgrade(connection) == []
    assert state() == (new_columns, rows)
    pg.commit()
    vector = embedder.embed(["refund window"])[0]
    assert "refund" in search(pg, user.id, vector, 4)[0].content
    with pytest.raises(ValueError, match="unknown migration"):
        downgrade(pg.connection(), "nope")


def test_keyword_search_uses_the_index_and_stays_inside_one_account(pg, embedder):
    ids = []
    for name in ("one", "two"):
        user = User(email=f"{name}@example.com", password_hash="x")
        pg.add(user)
        pg.commit()
        ids.append(user.id)
        ingest_document(pg, embedder, user.id, f"{name}.md", b"# Lifespan\n\nSet response_model in main.py for " + name.encode())
    query = "how do I use `response_model` & main.py | ':*"
    vector = embedder.embed([query])[0]
    for mode in ("keyword", "hybrid"):
        assert [hit.filename for hit in retrieve(pg, ids[0], query, vector, 10, mode)] == ["one.md"]
    # The heading is searched too, and a question with only common words finds nothing.
    assert retrieve(pg, ids[0], "lifespans", vector, 10, "keyword")[0].section_url == "one.md#lifespan"
    assert retrieve(pg, ids[0], "what is the", vector, 10, "keyword") == []

    pg.execute(text("SET LOCAL enable_seqscan = off"))
    pg.execute(text("DROP INDEX ix_chunks_user_id"))
    where = "user_id = :user AND search_vector @@ to_tsquery('english', 'lifespan')"
    plan = "\n".join(pg.scalars(text(f"EXPLAIN SELECT id FROM chunks WHERE {where}"), {"user": ids[0]}))
    pg.rollback()
    assert "ix_chunks_search_vector" in plan
