"""Fixed-window request limits, shared through Redis with an in-memory fallback."""

import ipaddress
import math
import threading
import time

from fastapi import Depends, Request

from app.config import get_settings
from app.dependencies import get_current_user
from app.models.tables import User
from app.utils.errors import LimitError


def parse_limit(value: str) -> tuple[int, int]:
    """Read "5/3600" as 5 requests per 3600 seconds."""
    count, _, seconds = value.partition("/")
    limit, window = int(count), int(seconds)
    if limit < 1 or window < 1:
        raise ValueError(f"invalid rate limit: {value!r}")
    return limit, window


def client_key(host: str) -> str:
    """One IPv6 customer usually controls a whole /64, so count it as one client."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    if address.version == 6:
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


class RateLimiter:
    """Counts every request in memory and, when it is available, in Redis.

    The higher count wins, so a Redis outage cannot reset a client's limit.
    """

    def __init__(self, cache=None, clock=time.time):
        self._cache = cache
        self._clock = clock
        self._memory: dict[str, tuple[int, float]] = {}
        self._next_cleanup = 0.0
        self._lock = threading.Lock()

    def hit(self, scope: str, key: str, limit: int, window: int) -> int | None:
        """Count one request. Return seconds to wait if it is over the limit."""
        now = self._clock()
        slot = int(now // window)
        ends_at = (slot + 1) * window
        name = f"documind:limit:{scope}:{key}:{window}:{slot}"
        count = self._count_in_memory(name, ends_at, now)
        shared = self._cache.increment(name, window) if self._cache else None
        if max(count, shared or 0) <= limit:
            return None
        return max(1, math.ceil(ends_at - now))

    def _count_in_memory(self, name: str, ends_at: float, now: float) -> int:
        with self._lock:
            if now >= self._next_cleanup:
                self._memory = {k: v for k, v in self._memory.items() if v[1] > now}
                self._next_cleanup = now + 60
            count = self._memory.get(name, (0, ends_at))[0] + 1
            self._memory[name] = (count, ends_at)
            return count


def _check(request: Request, scope: str, key: str) -> None:
    limit, window = parse_limit(getattr(get_settings(), f"rate_limit_{scope}"))
    retry_after = request.app.state.limiter.hit(scope, key, limit, window)
    if retry_after is not None:
        raise LimitError("Too many requests. Try again later.", retry_after)


DAY = 86400


def _daily_cap(name: str, settings_prefix: str):
    def dependency(request: Request, user: User = Depends(get_current_user)) -> None:
        settings = get_settings()
        limiter = request.app.state.limiter
        # The user's own cap comes first, so a capped user cannot use up everyone's.
        wait = limiter.hit(f"{name}-day", f"user:{user.id}", getattr(settings, f"{settings_prefix}_per_user"), DAY)
        if wait is not None:
            raise LimitError(f"You have reached the daily {name} limit. Try again tomorrow.", wait)
        wait = limiter.hit(f"{name}-day", "total", getattr(settings, f"{settings_prefix}_total"), DAY)
        if wait is not None:
            raise LimitError(f"This service has reached its daily {name} limit. Try again tomorrow.", wait)

    return Depends(dependency)


daily_chat_cap = _daily_cap("chat", "daily_chats")
daily_support_cap = _daily_cap("support", "daily_support")


def _client_host(request: Request) -> str:
    # uvicorn replaces this with the forwarded address only for a trusted proxy.
    return client_key(request.client.host if request.client else "unknown")


def limit_by_ip(scope: str):
    def dependency(request: Request) -> None:
        _check(request, scope, f"ip:{_client_host(request)}")

    return Depends(dependency)


def limit_by_user_and_ip(scope: str):
    def dependency(request: Request, user: User = Depends(get_current_user)) -> None:
        _check(request, scope, f"user:{user.id}")
        _check(request, scope, f"ip:{_client_host(request)}")

    return Depends(dependency)
