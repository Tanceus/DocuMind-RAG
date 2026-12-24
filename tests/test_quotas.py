import json

import httpx
import pytest

from app.config import get_settings
from app.services.llm_service import OpenAICompatibleLLM
from app.utils.errors import DocuMindError


def _account(client, email):
    body = {"email": email, "password": "password123"}
    client.post("/auth/register", json=body)
    return {"Authorization": f"Bearer {client.post('/auth/login', json=body).json()['access_token']}"}


def _upload(client, headers, name="a.txt"):
    return client.post("/documents", headers=headers, files={"file": (name, b"hello world", "text/plain")})


def _chat(client, headers):
    return client.post("/chat", headers=headers, json={"question": "hello"})


def test_document_limit_is_per_user_and_frees_up_after_a_delete(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_documents_per_user", 2)
    ada, grace = _account(client, "ada@example.com"), _account(client, "grace@example.com")
    first = _upload(client, ada)
    assert (first.status_code, _upload(client, ada).status_code) == (201, 201)
    refused = _upload(client, ada)
    assert refused.status_code == 409
    assert "2" in refused.json()["detail"]
    assert _upload(client, grace).status_code == 201
    client.delete(f"/documents/{first.json()['id']}", headers=ada)
    assert _upload(client, ada).status_code == 201


def test_a_full_account_is_refused_before_embedding(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_documents_per_user", 0)
    ada = _account(client, "ada@example.com")
    monkeypatch.setattr(client.app.state.embedder, "embed", lambda _texts: pytest.fail("embedded a refused file"))
    assert _upload(client, ada).status_code == 409


def test_daily_chat_cap_per_user(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "daily_chats_per_user", 2)
    ada, grace = _account(client, "ada@example.com"), _account(client, "grace@example.com")
    assert [_chat(client, ada).status_code for _ in range(3)] == [200, 200, 429]
    refused = _chat(client, ada)
    assert "daily" in refused.json()["detail"].lower()
    assert int(refused.headers["Retry-After"]) <= 86400
    assert _chat(client, grace).status_code == 200


def test_daily_chat_cap_overall(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "daily_chats_total", 3)
    ada, grace = _account(client, "ada@example.com"), _account(client, "grace@example.com")
    assert [_chat(client, ada).status_code for _ in range(2)] == [200, 200]
    assert [_chat(client, grace).status_code for _ in range(2)] == [200, 429]


def test_a_capped_user_does_not_use_up_the_overall_cap(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "daily_chats_per_user", 1)
    monkeypatch.setattr(get_settings(), "daily_chats_total", 2)
    ada, grace = _account(client, "ada@example.com"), _account(client, "grace@example.com")
    assert [_chat(client, ada).status_code for _ in range(4)] == [200, 429, 429, 429]
    assert _chat(client, grace).status_code == 200


def _llm(content, seen):
    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return OpenAICompatibleLLM("https://llm.example/v1", "test-key", "some-model", max_tokens=123, client=client)


def test_llm_calls_send_max_tokens():
    seen = []
    assert _llm("ok", seen).generate("q", [], []) == "ok"
    assert seen[0]["max_tokens"] == 123


@pytest.mark.parametrize("content", [None, "", "  "])
def test_an_empty_llm_reply_is_a_failed_call(content):
    with pytest.raises(DocuMindError) as caught:
        _llm(content, []).generate("q", [], [])
    assert caught.value.status_code == 502
