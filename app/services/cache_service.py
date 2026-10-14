import json
import logging
import time

logger = logging.getLogger("documind")


class MemoryCache:
    def __init__(self):
        self._items: dict[str, tuple[float, str]] = {}

    def ping(self) -> bool:
        return True

    def get_json(self, key: str):
        item = self._items.get(key)
        if item is None:
            return None
        expires_at, raw = item
        if expires_at < time.time():
            self._items.pop(key, None)
            return None
        return json.loads(raw)

    def set_json(self, key: str, value, ttl: int) -> None:
        self._items[key] = (time.time() + ttl, json.dumps(value))


class RedisCache:
    def __init__(self, url: str):
        import redis

        self.client = redis.Redis.from_url(
            url, decode_responses=True, socket_connect_timeout=2, socket_timeout=2
        )

    def ping(self) -> bool:
        try:
            return bool(self.client.ping())
        except Exception:
            logger.warning("redis ping failed", exc_info=True)
            return False

    def get_json(self, key: str):
        try:
            raw = self.client.get(key)
        except Exception:
            logger.warning("redis get failed", exc_info=True)
            return None
        if not raw:
            return None
        return json.loads(raw)

    def set_json(self, key: str, value, ttl: int) -> None:
        try:
            self.client.setex(key, ttl, json.dumps(value))
        except Exception:
            logger.warning("redis set failed", exc_info=True)


def build_cache(settings):
    if settings.testing:
        return MemoryCache()
    return RedisCache(settings.redis_url)
