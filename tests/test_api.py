from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HANDBOOK = (ROOT / "samples" / "employee_handbook.txt").read_bytes()


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] is True
    assert body["cache"] is True
    assert body["embedding_backend"] == "hashing"


def test_auth_required(client):
    assert client.get("/documents").status_code == 401
    assert client.post("/chat", json={"question": "hi"}).status_code == 401


def test_login_rejects_bad_password(client):
    client.post("/auth/register", json={"email": "ada@example.com", "password": "password123"})
    response = client.post("/auth/login", json={"email": "ada@example.com", "password": "nope-nope"})
    assert response.status_code == 401


def test_upload_search_chat_and_isolation(client, auth_header):
    upload = client.post(
        "/documents",
        headers=auth_header,
        files={"file": ("employee_handbook.txt", HANDBOOK, "text/plain")},
    )
    assert upload.status_code == 201
    document = upload.json()
    assert document["chunk_count"] >= 5

    listed = client.get("/documents", headers=auth_header)
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    search = client.post("/search", headers=auth_header, json={"query": "What is the refund window?", "top_k": 3})
    assert search.status_code == 200
    hits = search.json()
    assert hits
    assert any("30" in hit["excerpt"] for hit in hits)
    assert hits[0]["score"] > 0

    chat = client.post("/chat", headers=auth_header, json={"question": "What is the refund window?"})
    assert chat.status_code == 200
    body = chat.json()
    assert "30" in body["answer"]
    assert body["sources"]
    assert body["retrieval"]["cached"] is False
    assert body["retrieval"]["hit_count"] >= 1

    missing = client.post("/chat", headers=auth_header, json={"question": "What is the CEO's favorite color?"})
    assert missing.status_code == 200
    assert "not contained" in missing.json()["answer"].lower()

    again = client.post("/chat", headers=auth_header, json={"question": "What is the refund window?"})
    assert again.json()["retrieval"]["cached"] is True

    history = client.get(f"/conversations/{body['conversation_id']}", headers=auth_header)
    assert history.status_code == 200
    roles = [message["role"] for message in history.json()["messages"]]
    assert roles[0] == "user"
    assert "assistant" in roles

    other = client.post("/auth/register", json={"email": "grace@example.com", "password": "password123"})
    assert other.status_code == 201
    other_login = client.post("/auth/login", json={"email": "grace@example.com", "password": "password123"})
    other_header = {"Authorization": f"Bearer {other_login.json()['access_token']}"}
    assert client.get("/documents", headers=other_header).json() == []
    hidden = client.get(f"/documents/{document['id']}", headers=other_header)
    assert hidden.status_code == 404
    other_search = client.post("/search", headers=other_header, json={"query": "refund window"})
    assert other_search.json() == []


def test_invalid_upload_and_long_query(client, auth_header, monkeypatch):
    from app.config import get_settings

    rejected = client.post(
        "/documents",
        headers=auth_header,
        files={"file": ("notes.exe", b"hello", "application/octet-stream")},
    )
    assert rejected.status_code == 400

    empty = client.post(
        "/documents",
        headers=auth_header,
        files={"file": ("empty.txt", b"   ", "text/plain")},
    )
    assert empty.status_code == 400

    monkeypatch.setattr(get_settings(), "max_upload_bytes", 16)
    too_big = client.post(
        "/documents",
        headers=auth_header,
        files={"file": ("big.txt", b"x" * 40, "text/plain")},
    )
    assert too_big.status_code == 413

    monkeypatch.setattr(get_settings(), "max_query_chars", 12)
    long_query = client.post("/chat", headers=auth_header, json={"question": "this question is too long"})
    assert long_query.status_code == 400


def test_bad_bearer_token(client):
    response = client.get("/auth/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert response.status_code == 401


def test_failed_answer_leaves_no_empty_conversation(client, auth_header, monkeypatch):
    from app.utils.errors import DocuMindError

    def fail(**_kwargs):
        raise DocuMindError("language model request failed", status_code=502)

    monkeypatch.setattr(client.app.state.rag.llm, "generate", fail)
    response = client.post("/chat", headers=auth_header, json={"question": "What is the refund window?"})
    assert response.status_code == 502
    assert client.get("/conversations", headers=auth_header).json() == []


def test_follow_up_stays_in_the_same_conversation(client, auth_header):
    first = client.post("/chat", headers=auth_header, json={"question": "First question?"}).json()
    second = client.post(
        "/chat",
        headers=auth_header,
        json={"question": "Second question?", "conversation_id": first["conversation_id"]},
    ).json()
    assert second["conversation_id"] == first["conversation_id"]
    listed = client.get("/conversations", headers=auth_header).json()
    assert [row["title"] for row in listed] == ["First question?"]
    messages = client.get(f"/conversations/{first['conversation_id']}", headers=auth_header).json()["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "user", "assistant"]
