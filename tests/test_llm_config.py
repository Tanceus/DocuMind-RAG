import pytest

from app.config import Settings
from app.services.llm_service import ExtractiveLLM, OpenAICompatibleLLM, build_llm


def _settings(**values):
    return Settings(_env_file=None, **values)


def test_extractive_is_the_default(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    assert isinstance(build_llm(_settings()), ExtractiveLLM)


@pytest.mark.parametrize("key", ["", "   "])
def test_openai_without_a_key_fails_instead_of_falling_back(key):
    with pytest.raises(RuntimeError, match="LLM_API_KEY"):
        build_llm(_settings(llm_provider="openai", llm_api_key=key))


def test_unknown_provider_is_rejected():
    with pytest.raises(RuntimeError, match="LLM_PROVIDER"):
        build_llm(_settings(llm_provider="opnai", llm_api_key="test-key"))


def test_openai_uses_the_configured_endpoint_and_model():
    llm = build_llm(
        _settings(
            llm_provider="openai",
            llm_api_key="test-key",
            llm_api_base="https://llm.example/v1/",
            llm_model="some-model",
        )
    )
    assert isinstance(llm, OpenAICompatibleLLM)
    assert (llm.base_url, llm.model) == ("https://llm.example/v1", "some-model")
