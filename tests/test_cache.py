from app.services.cache_service import RedisCache


class FakeRedis:
    def __init__(self):
        self.calls = 0
        self.down = True

    def _call(self, result):
        self.calls += 1
        if self.down:
            raise ConnectionError("redis is down")
        return result

    def get(self, key):
        return self._call('{"answer": "30 days"}')

    def setex(self, key, ttl, value):
        return self._call(True)

    def ping(self):
        return self._call(True)


def _cache():
    now = [100.0]
    cache = RedisCache("redis://unused:6379/0", cooldown_seconds=30, clock=lambda: now[0])
    cache.client = FakeRedis()
    return cache, now


def test_redis_is_skipped_after_a_failure():
    cache, _ = _cache()
    assert cache.get_json("key") is None
    cache.set_json("key", {"answer": "x"}, 60)
    assert cache.get_json("key") is None
    assert cache.client.calls == 1


def test_redis_is_tried_again_after_the_cooldown():
    cache, now = _cache()
    cache.get_json("key")
    cache.client.down = False
    now[0] += 29
    assert cache.get_json("key") is None
    now[0] += 2
    assert cache.get_json("key") == {"answer": "30 days"}


def test_health_ping_always_probes_and_restores_the_cache():
    cache, _ = _cache()
    assert cache.ping() is False
    cache.client.down = False
    assert cache.get_json("key") is None
    assert cache.ping() is True
    assert cache.get_json("key") == {"answer": "30 days"}
