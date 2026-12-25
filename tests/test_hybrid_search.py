import pytest

from app.config import get_settings
from app.models.tables import Chunk, Document, User
from app.services.rag_service import settings_fingerprint
from app.services.retrieval_service import RetrievedChunk, keywords, reciprocal_rank_fusion, retrieve


def hit(name: str, score: float = 0.5) -> RetrievedChunk:
    return RetrievedChunk(name, "d", "f.txt", 0, "text", score)


def test_fusion_rewards_chunks_found_by_both_methods():
    a, b, c, d = map(hit, "abcd")
    fused = reciprocal_rank_fusion([[a, b, c], [d, b]])
    assert [h.chunk_id for h in fused] == ["b", "a", "d", "c"]
    assert reciprocal_rank_fusion([[], []]) == []


def test_keywords_cannot_contain_search_operators():
    assert keywords("response_model & !drop | 'x':* <-> main.py main") == ["response", "model", "drop", "x", "main", "py"]
    assert keywords("?! --") == []
    assert len(keywords(" ".join(f"w{n}" for n in range(500)))) == 64


def _store(db, email, contents):
    user = User(email=email, password_hash="x")
    db.add(user)
    db.flush()
    document = Document(user_id=user.id, filename="f.txt", byte_size=1, chunk_count=len(contents))
    db.add(document)
    db.flush()
    for index, (content, vector) in enumerate(contents):
        padded = vector + [0.0] * (384 - len(vector))
        db.add(Chunk(document_id=document.id, user_id=user.id, filename="f.txt", chunk_index=index, content=content, embedding=padded))
    db.commit()
    return user.id


def test_every_mode_only_reads_the_users_own_chunks(db):
    query = [1.0] + [0.0] * 383
    user = _store(db, "a@example.com", [("near meaning", [1.0, 0.1]), ("exact lifespan word", [0.0, 1.0]), ("neither", [0.1, 1.0])])
    _store(db, "b@example.com", [("lifespan lifespan secret", [1.0])])
    found = {mode: [h.content for h in retrieve(db, user, "lifespan", query, 3, mode)] for mode in ("vector", "keyword", "hybrid")}
    assert found["vector"][0] == "near meaning"
    assert found["keyword"] == ["exact lifespan word"]
    assert found["hybrid"][0] == "exact lifespan word"
    assert "secret" not in str(found)
    assert retrieve(db, user, "?!", query, 3, "keyword") == []
    with pytest.raises(ValueError, match="unknown retrieval mode"):
        retrieve(db, user, "x", query, 3, "other")


def test_a_search_setting_change_does_not_reuse_cached_answers(client, auth_header, monkeypatch):
    files = {"file": ("a.txt", b"The refund window is 30 days.", "text/plain")}
    client.post("/documents", headers=auth_header, files=files)

    def cached():
        body = client.post("/chat", headers=auth_header, json={"question": "What is the refund window?"}).json()
        return body["retrieval"]["cached"]

    assert [cached(), cached()] == [False, True]
    before = settings_fingerprint(get_settings())
    monkeypatch.setattr(get_settings(), "retrieval_mode", "hybrid")
    assert settings_fingerprint(get_settings()) != before
    assert [cached(), cached()] == [False, True]
