import hashlib

import pytest

from app.services.auth_service import (
    authenticate,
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


def test_failed_logins_cost_the_same_for_known_and_unknown_emails(db, monkeypatch):
    register_user(db, "ada@example.com", "password123")
    calls = []
    real = hashlib.pbkdf2_hmac

    def counted(*args):
        calls.append(args[0])
        return real(*args)

    monkeypatch.setattr(hashlib, "pbkdf2_hmac", counted)

    def cost(email):
        calls.clear()
        with pytest.raises(AuthError):
            authenticate(db, email, "wrong-password")
        return len(calls)

    # Unknown first: a hash built lazily on that call would show up here.
    assert cost("nobody@example.com") == 1
    assert cost("ada@example.com") == 1


def test_rejects_bad_token():
    with pytest.raises(AuthError):
        decode_access_token("not-a-token")
