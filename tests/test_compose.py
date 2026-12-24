"""Static checks on the Compose files. They do not start Docker."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _load(name):
    return yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))


def test_llm_settings_are_passed_through_with_extractive_as_the_default():
    environment = _load("docker-compose.yml")["services"]["api"]["environment"]
    assert environment["LLM_PROVIDER"] == "${LLM_PROVIDER:-extractive}"
    for name in ("LLM_API_BASE", "LLM_API_KEY", "LLM_MODEL"):
        assert environment[name].startswith("${" + name)
