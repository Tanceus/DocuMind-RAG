import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app

PUBLIC_SECRET = "dev-only-change-me-32-characters"


def _start(monkeypatch, **overrides):
    for name, value in overrides.items():
        monkeypatch.setattr(get_settings(), name, value)
    with TestClient(create_app()) as client:
        return client.get("/health").status_code


@pytest.mark.parametrize("secret", [PUBLIC_SECRET, "", "too-short"])
def test_refuses_to_start_with_an_unsafe_jwt_secret(db, monkeypatch, secret):
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        _start(monkeypatch, jwt_secret=secret)


def test_starts_with_a_private_jwt_secret(db, monkeypatch):
    assert _start(monkeypatch, jwt_secret="a-private-secret-of-at-least-32-bytes") == 200


def test_development_mode_allows_the_public_secret(db, monkeypatch):
    assert _start(monkeypatch, app_env="development", jwt_secret=PUBLIC_SECRET) == 200


def test_validation_errors_do_not_echo_submitted_values(client):
    response = client.post("/auth/register", json={"email": "ada@example.com", "password": "hunter2"})
    assert response.status_code == 422
    assert "hunter2" not in response.text
    detail = response.json()["detail"][0]
    assert detail["loc"] == ["body", "password"]
    assert "at least 8 characters" in detail["msg"]


def test_custom_validator_errors_are_still_readable(client):
    response = client.post("/auth/register", json={"email": "not-an-email", "password": "password123"})
    assert response.status_code == 422
    assert "invalid email" in response.json()["detail"][0]["msg"]


def test_production_stack_refuses_development_mode(db, monkeypatch):
    with pytest.raises(RuntimeError, match="APP_ENV=production"):
        _start(monkeypatch, app_env="development", require_production=True, jwt_secret="x" * 40)
