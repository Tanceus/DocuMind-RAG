"""Live checks against a running DocuMind API. Used after docker compose up."""

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
HANDBOOK = Path(__file__).resolve().parents[1] / "samples" / "employee_handbook.txt"


def request(method, path, payload=None, token=None, form=None):
    data = None
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    if form is not None:
        data = form
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as response:
            body = response.read()
            return response.status, json.loads(body) if body else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = raw
        return exc.code, parsed


def multipart(filename: str, content: bytes) -> tuple[bytes, str]:
    boundary = "----DocuMindBoundary"
    parts = [
        f"--{boundary}\r\n".encode(),
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode(),
        b"Content-Type: text/plain\r\n\r\n",
        content,
        f"\r\n--{boundary}--\r\n".encode(),
    ]
    return b"".join(parts), boundary


def main() -> None:
    status, health = request("GET", "/health")
    assert status == 200, health
    assert health["database"] is True, health
    assert health["cache"] is True, health
    assert health["embedding_backend"] == "sentence_transformers", health

    status, _ = request("GET", "/documents")
    assert status == 401

    status, _ = request("POST", "/auth/register", {"email": "ada@example.com", "password": "password123"})
    assert status in (201, 409)
    status, token_body = request("POST", "/auth/login", {"email": "ada@example.com", "password": "password123"})
    assert status == 200, token_body
    token = token_body["access_token"]

    body, boundary = multipart("employee_handbook.txt", HANDBOOK.read_bytes())
    req = urllib.request.Request(BASE + "/documents", data=body, method="POST")
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    with urllib.request.urlopen(req, timeout=180) as response:
        uploaded = json.loads(response.read())
    assert uploaded["chunk_count"] >= 1, uploaded

    status, hits = request("POST", "/search", {"query": "What is the refund window?", "top_k": 3}, token)
    assert status == 200 and hits, hits
    assert any("30" in hit["excerpt"] or "refund" in hit["excerpt"].lower() for hit in hits), hits

    status, chat = request("POST", "/chat", {"question": "What is the refund window?"}, token)
    assert status == 200, chat
    assert "30" in chat["answer"], chat
    assert chat["sources"], chat

    status, missing = request("POST", "/chat", {"question": "What is the CEO's favorite color?"}, token)
    assert status == 200, missing
    assert "not contained" in missing["answer"].lower(), missing

    status, again = request("POST", "/chat", {"question": "What is the refund window?"}, token)
    assert status == 200 and again["retrieval"]["cached"] is True, again

    status, rejected = request("POST", "/chat", {"question": "x" * 5000}, token)
    assert status == 422, rejected

    print(json.dumps({"health": health, "chat": chat, "cached": again["retrieval"]}, indent=2))


if __name__ == "__main__":
    main()
