import os
import tempfile
from pathlib import Path

_db_path = Path(tempfile.gettempdir()) / "documind_pytest.db"
if _db_path.exists():
    _db_path.unlink()

os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{_db_path.as_posix()}"
os.environ["TESTING"] = "true"
os.environ["APP_ENV"] = "production"
os.environ["JWT_SECRET"] = "test-secret-key-with-32-bytes-min"
os.environ["LLM_PROVIDER"] = "extractive"
os.environ["EMBEDDING_BACKEND"] = "hashing"
os.environ["INIT_DB_ON_STARTUP"] = "true"

import pytest
from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine, init_db
from app.main import create_app


@pytest.fixture()
def db():
    Base.metadata.drop_all(bind=engine)
    init_db()
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client(db):
    application = create_app()
    with TestClient(application) as test_client:
        yield test_client


@pytest.fixture()
def auth_header(client):
    response = client.post(
        "/auth/register",
        json={"email": "ada@example.com", "password": "password123"},
    )
    assert response.status_code == 201
    login = client.post(
        "/auth/login",
        json={"email": "ada@example.com", "password": "password123"},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
