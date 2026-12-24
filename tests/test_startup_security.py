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
