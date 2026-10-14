import pytest

from app.services.auth_service import (
    create_access_token,
    decode_access_token,
    hash_password,
    register_user,
    verify_password,
)
from app.utils.errors import AuthError, DocuMindError


def test_password_round_trip():
    stored = hash_password("password123")
    assert verify_password("password123", stored)
    assert not verify_password("wrong-password", stored)


def test_register_and_token(db):
    user = register_user(db, "ada@example.com", "password123")
    token = create_access_token(user.id)
    assert decode_access_token(token) == user.id


def test_duplicate_email(db):
    register_user(db, "ada@example.com", "password123")
    with pytest.raises(DocuMindError) as caught:
        register_user(db, "ada@example.com", "password123")
    assert caught.value.status_code == 409


def test_rejects_bad_token():
    with pytest.raises(AuthError):
        decode_access_token("not-a-token")
