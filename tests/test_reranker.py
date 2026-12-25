from app.config import get_settings
from app.services.rerank_service import CrossEncoderReranker, build_reranker
from app.services.retrieval_service import RetrievedChunk

HITS = [RetrievedChunk(name, "d", "f.md", 0, name, 0.5) for name in ("a", "b", "c")]


def reranker_returning(result):
    reranker = CrossEncoderReranker("model", "revision")
    calls = []

    def predict(pairs):
        calls.append(pairs)
        if isinstance(result, Exception):
            raise result
        return result

    reranker._predict = predict
    return reranker, calls


def test_it_reorders_and_scores_between_0_and_1():
    reranker, _ = reranker_returning([-900.0, 3.0, 0.0])
    ranked = reranker.rerank("q", HITS)
    assert [hit.chunk_id for hit in ranked] == ["b", "c", "a"]
    assert ranked[1].rerank_score == 0.5 and 0 <= ranked[2].rerank_score < 0.001
    assert HITS[0].rerank_score is None


def test_a_failure_keeps_the_search_order_and_is_not_retried():
    for bad in (OSError("no model"), [1.0], [1.0, float("nan"), 0.0]):
        reranker, calls = reranker_returning(bad)
        assert reranker.rerank("q", HITS) == HITS
        assert reranker.rerank("q", HITS) == HITS
        assert len(calls) == 1


def test_it_is_off_by_default():
    assert build_reranker(get_settings()) is None


def test_the_api_starts_and_answers_when_the_model_cannot_load(monkeypatch, db):
    from fastapi.testclient import TestClient

    from app.main import create_app

    broken, calls = reranker_returning(OSError("no model"))
    monkeypatch.setattr("app.main.build_reranker", lambda settings: broken)
    with TestClient(create_app()) as client:
        body = {"email": "r@example.com", "password": "password123"}
        client.post("/auth/register", json=body)
        header = {"Authorization": "Bearer " + client.post("/auth/login", json=body).json()["access_token"]}
        client.post("/documents", headers=header, files={"file": ("a.txt", b"Refunds take 30 days.", "text/plain")})
        found = client.post("/search", headers=header, json={"query": "refunds"})
    assert found.status_code == 200 and found.json()[0]["filename"] == "a.txt"
    assert len(calls) == 1
