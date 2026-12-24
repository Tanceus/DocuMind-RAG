import pytest

from app.config import get_settings
from app.services.cache_service import RedisCache
from app.services.rate_limit import RateLimiter, client_key, parse_limit


class FakeRedis:
    def __init__(self):
        self.counts = {}
        self.down = False

    def eval(self, _script, _numkeys, key, _ttl):
        if self.down:
            raise ConnectionError("redis is down")
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]


def _limiter(redis=None):
    now = [1_000_000.0]
    cache = None
    if redis is not None:
        cache = RedisCache("redis://unused:6379/0")
        cache.client = redis
    return RateLimiter(cache, clock=lambda: now[0]), now


def _allowed(limiter, count, key="1.2.3.4"):
    return [limiter.hit("login", key, 3, 60) is None for _ in range(count)]


def test_requests_over_the_limit_are_refused_until_the_window_ends():
    limiter, now = _limiter()
    assert _allowed(limiter, 4) == [True, True, True, False]
    retry_after = limiter.hit("login", "1.2.3.4", 3, 60)
    assert 0 < retry_after <= 60
    now[0] += retry_after
    assert _allowed(limiter, 1) == [True]


def test_clients_and_scopes_are_counted_apart():
    limiter, _ = _limiter()
    _allowed(limiter, 4)
    assert _allowed(limiter, 1, key="5.6.7.8") == [True]
    assert limiter.hit("chat", "1.2.3.4", 3, 60) is None


def test_two_api_processes_share_the_redis_count():
    redis = FakeRedis()
    first, _ = _limiter(redis)
    second, _ = _limiter(redis)
    assert _allowed(first, 2) == [True, True]
    assert _allowed(second, 2) == [True, False]


def test_limits_still_hold_when_redis_fails_midway():
    redis = FakeRedis()
    limiter, _ = _limiter(redis)
    assert _allowed(limiter, 2) == [True, True]
    redis.down = True
    assert _allowed(limiter, 2) == [True, False]


def test_memory_does_not_grow_without_bound():
    limiter, now = _limiter()
    for index in range(500):
        limiter.hit("login", f"client-{index}", 3, 60)
    now[0] += 120
    limiter.hit("login", "later", 3, 60)
    assert len(limiter._memory) == 1


def test_ipv6_clients_are_grouped_by_network():
    assert client_key("2001:db8:1:2::1") == client_key("2001:db8:1:2:ffff::9")
    assert client_key("2001:db8:1:2::1") != client_key("2001:db8:1:3::1")
    assert client_key("::ffff:203.0.113.9") == "203.0.113.9"
    assert client_key("203.0.113.9") == "203.0.113.9"


def test_limit_format():
    assert parse_limit("5/3600") == (5, 3600)
    for bad in ("5", "0/60", "5/0", "a/b", ""):
        with pytest.raises(ValueError):
            parse_limit(bad)


def _statuses(call, times):
    return [call().status_code for _ in range(times)]


def test_register_and_login_are_limited(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_register", "2/3600")
    monkeypatch.setattr(get_settings(), "rate_limit_login", "2/60")
    emails = iter(range(10))
    register = lambda: client.post(
        "/auth/register", json={"email": f"user{next(emails)}@example.com", "password": "password123"}
    )
    login = lambda: client.post("/auth/login", json={"email": "user0@example.com", "password": "wrong"})
    assert _statuses(register, 3) == [201, 201, 429]
    assert _statuses(login, 3) == [401, 401, 429]
    refused = login()
    assert 0 < int(refused.headers["Retry-After"]) <= 60
    assert "Too many" in refused.json()["detail"]


def test_upload_search_and_chat_are_limited(client, auth_header, monkeypatch):
    for scope in ("upload", "search", "chat"):
        monkeypatch.setattr(get_settings(), f"rate_limit_{scope}", "1/60")
    upload = lambda: client.post("/documents", headers=auth_header, files={"file": ("a.txt", b"hello", "text/plain")})
    search = lambda: client.post("/search", headers=auth_header, json={"query": "hello"})
    chat = lambda: client.post("/chat", headers=auth_header, json={"question": "hello"})
    assert _statuses(upload, 2) == [201, 429]
    assert _statuses(search, 2) == [200, 429]
    assert _statuses(chat, 2) == [200, 429]


def test_a_forged_forwarded_header_does_not_reset_the_limit(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_login", "2/60")
    statuses = [
        client.post(
            "/auth/login",
            json={"email": "a@example.com", "password": "wrong"},
            headers={"X-Forwarded-For": f"9.9.9.{index}", "X-Real-IP": f"9.9.9.{index}"},
        ).status_code
        for index in range(3)
    ]
    assert statuses == [401, 401, 429]
