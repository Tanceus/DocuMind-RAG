import pytest
from sqlalchemy import func, select

from app.models.tables import Chunk, Document, User
from app.services import knowledge_base
from app.services.embedding_service import HashingEmbedder
from app.services.knowledge_base import KNOWLEDGE_BASE_USER_ID, remove_knowledge_base, replace_knowledge_base
from app.services.retrieval_service import search

PAGES = {
    "tutorial/cors.md": "# CORS\n\nUse CORSMiddleware to allow a frontend origin.",
    "tutorial/testing.md": "# Testing\n\nUse TestClient to test the app.",
}


@pytest.fixture()
def embedder():
    return HashingEmbedder(384)


def _count(db, model):
    return db.scalar(select(func.count()).select_from(model))


def test_loading_twice_replaces_the_pages(db, embedder):
    assert replace_knowledge_base(db, embedder, PAGES) == (2, 2)
    replace_knowledge_base(db, embedder, {"tutorial/cors.md": PAGES["tutorial/cors.md"]})
    assert db.scalars(select(Document.filename)).all() == ["tutorial/cors.md"]
    assert _count(db, Chunk) == 1
    assert _count(db, User) == 1


def test_a_failed_load_keeps_the_old_pages(db, embedder, monkeypatch):
    replace_knowledge_base(db, embedder, PAGES)
    monkeypatch.setattr(knowledge_base, "Chunk", None)
    monkeypatch.setattr(knowledge_base, "remove_knowledge_base", lambda db, commit: db.query(Chunk).delete())
    with pytest.raises(TypeError):
        replace_knowledge_base(db, embedder, PAGES)
    assert _count(db, Chunk) == 2


def test_more_pages_than_the_user_quota_can_be_loaded(db, embedder):
    pages = {f"page-{number}.md": f"Page number {number}" for number in range(25)}
    assert replace_knowledge_base(db, embedder, pages) == (25, 25)


def test_removing_keeps_user_documents(db, embedder, client, auth_header):
    client.post("/documents", headers=auth_header, files={"file": ("mine.txt", b"My own notes about CORS.", "text/plain")})
    replace_knowledge_base(db, embedder, PAGES)
    remove_knowledge_base(db)
    assert db.scalars(select(Document.filename)).all() == ["mine.txt"]
    assert db.scalars(select(Chunk.filename)).all() == ["mine.txt"]


def test_users_do_not_see_shared_pages_in_their_own_search(db, embedder, client, auth_header):
    replace_knowledge_base(db, embedder, PAGES)
    user_id = db.scalar(select(User.id).where(User.email == "ada@example.com"))
    vector = embedder.embed(["CORSMiddleware frontend origin"])[0]
    assert search(db, user_id, vector, 10) == []
    assert search(db, KNOWLEDGE_BASE_USER_ID, vector, 10)[0].filename == "tutorial/cors.md"
    assert client.get("/documents", headers=auth_header).json() == []


@pytest.mark.parametrize("password", ["disabled", "password123"])
def test_nobody_can_log_in_or_register_as_the_shared_account(db, embedder, client, password):
    replace_knowledge_base(db, embedder, PAGES)
    account = {"email": db.get(User, KNOWLEDGE_BASE_USER_ID).email, "password": password}
    assert client.post("/auth/login", json=account).status_code == 401
    assert client.post("/auth/register", json=account).status_code == 422
