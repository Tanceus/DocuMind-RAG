import threading

import pytest

from app.config import get_settings
from app.services.embedding_service import HashingEmbedder
from app.services.knowledge_base import replace_knowledge_base
from app.services.llm_service import build_support_model
from app.services.support_service import SupportService, hand_over
from app.utils.errors import DocuMindError

URL = "https://fastapi.tiangolo.com/tutorial/cors/#cors"
QUESTION = {"question": "Use CORSMiddleware to allow a frontend origin."}


@pytest.fixture()
def loaded(db):
    page = "# CORS { #cors }\n\nUse CORSMiddleware to allow a frontend origin."
    replace_knowledge_base(db, HashingEmbedder(384), {"tutorial/cors.md": page}, lambda *_: URL)


def test_it_answers_with_a_link_or_hands_over(client, auth_header, loaded):
    body = client.post("/support/answer", headers=auth_header, json=QUESTION).json()
    assert set(body) == {"decision", "answer", "citations", "reason"}
    assert (body["decision"], body["reason"]) == ("answer", "supported")
    assert body["citations"] == [{"title": "CORS", "section": "CORS", "url": URL, "quote": body["answer"]}]
    body = client.post("/support/answer", headers=auth_header, json={"question": "banana bread recipe"}).json()
    assert body == {"decision": "hand_over", "answer": None, "citations": [], "reason": "low_confidence"}


def test_it_needs_a_login_and_a_valid_question(client, auth_header, loaded):
    assert client.post("/support/answer", json=QUESTION).status_code == 401
    for body in ({}, {"question": " "}, {"question": "\x00"}, {"question": "x" * 2001}, {**QUESTION, "user_id": "1"}):
        response = client.post("/support/answer", headers=auth_header, json=body)
        assert response.status_code == 422, body


@pytest.mark.parametrize(
    "setting, value, message",
    [
        ("rate_limit_support", "2/3600", "Too many requests"),
        ("daily_support_per_user", 2, "You have reached the daily support limit"),
        ("daily_support_total", 2, "This service has reached its daily support limit"),
    ],
)
def test_it_is_limited_apart_from_the_chat(client, auth_header, loaded, monkeypatch, setting, value, message):
    monkeypatch.setattr(get_settings(), setting, value)
    codes = [client.post("/support/answer", headers=auth_header, json=QUESTION).status_code for _ in range(2)]
    refused = client.post("/support/answer", headers=auth_header, json=QUESTION)
    assert codes == [200, 200] and refused.status_code == 429
    assert message in refused.json()["detail"] and int(refused.headers["Retry-After"]) >= 1
    assert client.post("/chat", headers=auth_header, json={"question": "hello there"}).status_code == 200


def test_an_empty_knowledge_base_is_an_error_not_a_hand_over(client, auth_header):
    response = client.post("/support/answer", headers=auth_header, json=QUESTION)
    assert (response.status_code, response.json()["detail"]) == (503, "The knowledge base is not loaded.")


def test_slow_work_times_out_and_keeps_its_place(client, auth_header, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "support_timeout_seconds", 0.2)
    monkeypatch.setattr(settings, "support_max_parallel", 1)
    release = threading.Event()

    class Slow(SupportService):
        def answer(self, question):
            release.wait(10)
            return hand_over("low_confidence")

    slow = Slow(None, None, settings, None)
    monkeypatch.setattr(client.app.state, "support", slow)
    late = client.post("/support/answer", headers=auth_header, json=QUESTION)
    assert (late.status_code, late.json()["detail"]) == (504, "The answer took too long.")
    busy = client.post("/support/answer", headers=auth_header, json=QUESTION)
    assert busy.status_code == 503 and "busy" in busy.json()["detail"] and busy.headers["Retry-After"] == "2"
    release.set()
    slow._pool.submit(lambda: None).result(5)  # The pool has one thread, so the slow work has ended.
    assert client.post("/support/answer", headers=auth_header, json=QUESTION).status_code == 200


def test_a_model_can_word_the_answer_but_the_links_come_from_the_database(client, auth_header, loaded):
    class Model:
        def complete(self, system, user):
            return "Add the CORS middleware [1]."

    client.app.state.support.model = Model()
    body = client.post("/support/answer", headers=auth_header, json=QUESTION).json()
    assert (body["decision"], body["answer"]) == ("answer", "Add the CORS middleware [1].")
    assert [citation["url"] for citation in body["citations"]] == [URL]

    class Broken:
        def complete(self, system, user):
            raise DocuMindError("language model request failed", status_code=502)

    client.app.state.support.model = Broken()
    body = client.post("/support/answer", headers=auth_header, json=QUESTION).json()
    assert (body["decision"], body["reason"]) == ("hand_over", "model_failed")


def test_the_language_model_is_off_unless_it_is_enabled_here(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_provider", "openai")
    monkeypatch.setattr(settings, "llm_api_key", "")
    assert build_support_model(settings) is None
    monkeypatch.setattr(settings, "support_llm_enabled", True)
    with pytest.raises(RuntimeError, match="LLM_API_KEY"):
        build_support_model(settings)
