from types import SimpleNamespace

from sqlalchemy.dialects import postgresql

from app.models.tables import Chunk, Document, User
from app.services.embedding_service import HashingEmbedder
from app.services.retrieval_service import pg_search_statement, rank_chunks, search


def test_rank_returns_top_k_and_empty_input():
    embedder = HashingEmbedder(32)
    query = embedder.embed(["refund window"])[0]
    refund = SimpleNamespace(chunk_index=0, embedding=embedder.embed(["refund window policy"])[0])
    office = SimpleNamespace(chunk_index=1, embedding=embedder.embed(["austin office hours"])[0])
    ranked = rank_chunks([office, refund], query, k=1)
    assert len(ranked) == 1
    assert ranked[0][1] is refund
    assert rank_chunks([], query, k=3) == []


def test_python_search_is_scoped_to_the_user(db):
    embedder = HashingEmbedder(384)
    owner = User(email="ada@example.com", password_hash="x")
    other = User(email="grace@example.com", password_hash="x")
    db.add_all([owner, other])
    db.flush()
    own_doc = Document(user_id=owner.id, filename="own.txt", byte_size=10, chunk_count=1)
    other_doc = Document(user_id=other.id, filename="other.txt", byte_size=10, chunk_count=1)
    db.add_all([own_doc, other_doc])
    db.flush()
    db.add(
        Chunk(
            document_id=own_doc.id,
            user_id=owner.id,
            filename="own.txt",
            chunk_index=0,
            content="The refund window is 30 days.",
            embedding=embedder.embed(["The refund window is 30 days."])[0],
        )
    )
    db.add(
        Chunk(
            document_id=other_doc.id,
            user_id=other.id,
            filename="other.txt",
            chunk_index=0,
            content="The refund window is 30 days and more.",
            embedding=embedder.embed(["The refund window is 30 days and more."])[0],
        )
    )
    db.commit()
    query = embedder.embed(["refund window"])[0]
    hits = search(db, owner.id, query, k=4)
    assert len(hits) == 1
    assert hits[0].filename == "own.txt"
    assert search(db, "missing-user", query, k=4) == []


def test_postgres_statement_filters_by_user_and_uses_cosine_distance():
    statement = pg_search_statement("user-1", [0.1, 0.2], 3)
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "user_id" in sql
    assert "<=>" in sql
    assert "LIMIT" in sql
