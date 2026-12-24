import json
import logging
import time

logger = logging.getLogger("documind")

# One atomic step, so a crash cannot leave a counter without an expiry.
_INCREMENT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return count
"""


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

    def increment(self, key: str, ttl: int) -> int | None:
        return None


class RedisCache:
    """Redis cache that stops calling Redis for a while after a failure.

    The socket timeouts do not cover DNS lookup, which can block for several
    seconds per call when the Redis host is gone. After one failure, reads and
    writes return at once until the cooldown ends or a health ping succeeds.
    """

    def __init__(self, url: str, cooldown_seconds: float = 30, clock=time.monotonic):
        import redis

        self._cooldown_seconds = cooldown_seconds
        self._clock = clock
        self._retry_at = 0.0
        self.client = redis.Redis.from_url(
            url, decode_responses=True, socket_connect_timeout=2, socket_timeout=2
        )

    def ping(self) -> bool:
        try:
            alive = bool(self.client.ping())
            self._retry_at = 0.0
            return alive
        except Exception:
            self._pause()
            logger.warning("redis ping failed", exc_info=True)
            return False

    def _pause(self) -> None:
        self._retry_at = self._clock() + self._cooldown_seconds

    def _paused(self) -> bool:
        return self._clock() < self._retry_at

    def get_json(self, key: str):
        if self._paused():
            return None
        try:
            raw = self.client.get(key)
        except Exception:
            self._pause()
            logger.warning("redis get failed", exc_info=True)
            return None
        if not raw:
            return None
        return json.loads(raw)

    def set_json(self, key: str, value, ttl: int) -> None:
        if self._paused():
            return
        try:
            self.client.setex(key, ttl, json.dumps(value))
        except Exception:
            self._pause()
            logger.warning("redis set failed", exc_info=True)

    def increment(self, key: str, ttl: int) -> int | None:
        """Add one to a counter that expires. None means Redis is unavailable."""
        if self._paused():
            return None
        try:
            return int(self.client.eval(_INCREMENT, 1, key, ttl))
        except Exception:
            self._pause()
            logger.warning("redis increment failed", exc_info=True)
            return None


def build_cache(settings):
    if settings.testing:
        return MemoryCache()
    return RedisCache(settings.redis_url)
