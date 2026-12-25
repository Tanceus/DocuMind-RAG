"""Static checks on the Compose files. They do not start Docker."""

import re
from pathlib import Path

import pytest
import yaml

from app.config import Settings

ROOT = Path(__file__).resolve().parents[1]


def _load(name):
    return yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))


def test_llm_settings_are_passed_through_with_extractive_as_the_default():
    environment = _load("docker-compose.yml")["services"]["api"]["environment"]
    assert environment["LLM_PROVIDER"] == "${LLM_PROVIDER:-extractive}"
    for name in ("LLM_API_BASE", "LLM_API_KEY", "LLM_MODEL"):
        assert environment[name].startswith("${" + name)


PROD = "docker-compose.prod.yml"
REQUIRED = ("SITE_ADDRESS", "APP_ENV", "JWT_SECRET", "POSTGRES_PASSWORD")


def test_only_caddy_is_public_in_production():
    services = _load(PROD)["services"]
    assert [name for name, service in services.items() if "ports" in service] == ["caddy"]
    assert not any(service.get("network_mode") for service in services.values())


def test_databases_are_on_an_internal_network_only():
    config = _load(PROD)
    assert config["networks"]["data"]["internal"] is True
    for name in ("db", "redis"):
        assert config["services"][name]["networks"] == ["data"]


def test_production_secrets_have_no_defaults():
    text = (ROOT / PROD).read_text(encoding="utf-8")
    for name in REQUIRED:
        assert f"${{{name}:?" in text
        assert f"${{{name}:-" not in text
        assert f"${{{name}}}" not in text


@pytest.mark.parametrize("name", ["docker-compose.yml", PROD])
def test_every_service_restarts_and_rotates_its_logs(name):
    for service, config in _load(name)["services"].items():
        assert config.get("restart") == "unless-stopped", service
        assert config.get("logging") == {
            "driver": "json-file",
            "options": {"max-size": "10m", "max-file": "3"},
        }, service


def test_api_image_does_not_run_as_root():
    lines = (ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines()
    users = [line.split()[1] for line in lines if line.startswith("USER ")]
    assert users and users[-1] not in ("root", "0")


def test_production_env_example_has_no_secret_values():
    lines = (ROOT / ".env.production.example").read_text(encoding="utf-8").splitlines()
    values = dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))
    assert set(REQUIRED) <= set(values)
    # Left empty on purpose: Compose refuses to start until they are filled in.
    assert [values[name] for name in ("JWT_SECRET", "POSTGRES_PASSWORD", "LLM_API_KEY")] == ["", "", ""]
    text = (ROOT / PROD).read_text(encoding="utf-8")
    assert [name for name in values if f"${{{name}:" not in text] == []


@pytest.mark.parametrize("name", ["docker-compose.yml", PROD])
def test_search_settings_can_be_changed_and_match_the_code_defaults(name):
    environment = _load(name)["services"]["api"]["environment"]
    for field in (
        "markdown_chunking", "retrieval_mode", "reranker_enabled", "support_min_similarity",
        "support_min_rerank", "support_timeout_seconds", "support_llm_enabled",
    ):
        key = field.upper()
        default = re.fullmatch(rf"\$\{{{key}:-(.+)\}}", environment[key])[1]
        assert getattr(Settings(_env_file=None, **{field: default}), field) == Settings.model_fields[field].default
