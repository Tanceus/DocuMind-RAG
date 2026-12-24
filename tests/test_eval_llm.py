"""The eval against a chat model. No test here contacts a real model."""

import json

import pytest

from app.config import Settings
from app.services.llm_service import ABSTAIN_MESSAGE
from app.utils.errors import DocuMindError
from eval import run_eval


class FakeLLM:
    name = "openai"
    model = "fake-model"

    def __init__(self, reply=ABSTAIN_MESSAGE):
        self.reply = reply
        self.questions = []

    def generate(self, question, hits, history):
        self.questions.append(question)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


@pytest.fixture
def fake_llm(monkeypatch):
    llm = FakeLLM()
    settings = Settings(_env_file=None, llm_provider="openai", llm_api_key="test-key", llm_model="fake-model")
    monkeypatch.setattr(run_eval, "get_settings", lambda: settings)
    monkeypatch.setattr(run_eval, "build_llm", lambda _settings: llm)
    return llm


def _questions(split):
    return [item["question"] for item in run_eval.load_dataset() if item["split"] == split]


def test_the_given_llm_answers_and_is_named_in_the_report():
    llm = FakeLLM()
    report = run_eval.evaluate(llm=llm)
    assert (report["llm"], report["model"]) == ("openai", "fake-model")
    assert len(llm.questions) == len(run_eval.load_dataset())
    assert report["summary"]["dev"]["answerable_correct"] == 0
    assert report["summary"]["dev"]["unanswerable_refused"] == report["summary"]["dev"]["unanswerable_total"]


def test_a_failed_call_is_reported_and_never_counted_as_a_refusal():
    report = run_eval.evaluate(llm=FakeLLM(DocuMindError("language model request failed", status_code=502)))
    assert report["llm_errors"] == len(run_eval.load_dataset())
    assert all(split["unanswerable_refused"] == 0 for split in report["summary"].values())


def test_a_model_is_not_called_without_permission(fake_llm, capsys):
    with pytest.raises(SystemExit) as stopped:
        run_eval.main(["--llm", "configured"])
    assert f"{len(_questions('dev'))} calls" in str(stopped.value)
    assert "--allow-llm-calls" in str(stopped.value)
    assert fake_llm.questions == []


def test_a_model_runs_on_dev_unless_holdout_is_requested(fake_llm, capsys):
    with pytest.raises(SystemExit):
        run_eval.main(["--llm", "configured", "--allow-llm-calls"])
    assert fake_llm.questions == _questions("dev")
    assert list(json.loads(capsys.readouterr().out)["summary"]) == ["dev"]

    fake_llm.questions.clear()
    run_eval.main(["--llm", "configured", "--allow-llm-calls", "--split", "holdout"])
    assert fake_llm.questions == _questions("holdout")


def test_the_default_run_ignores_the_configured_model(fake_llm, capsys):
    run_eval.main([])
    assert fake_llm.questions == []
    assert list(json.loads(capsys.readouterr().out)["summary"]) == ["dev", "holdout"]
