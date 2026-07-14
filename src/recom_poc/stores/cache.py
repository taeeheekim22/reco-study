"""Result/feature cache with TTL (plan §9-6). Redis-backed, in-memory fallback for tests."""
from __future__ import annotations

import time

from recom_poc.common.config import settings


class _InMemoryCache:
    def __init__(self) -> None:
        self._store: dict[str, tuple[str, float | None]] = {}

    def get(self, key: str) -> str | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if expires_at is not None and time.monotonic() > expires_at:
            del self._store[key]
            return None
        return value

    def set(self, key: str, value: str, ttl_s: int | None = None) -> None:
        expires_at = time.monotonic() + ttl_s if ttl_s else None
        self._store[key] = (value, expires_at)

    def invalidate(self, key: str) -> None:
        self._store.pop(key, None)


class _RedisCache:
    def __init__(self, url: str) -> None:
        import redis

        self._r = redis.Redis.from_url(url, decode_responses=True)

    def get(self, key: str) -> str | None:
        return self._r.get(key)

    def set(self, key: str, value: str, ttl_s: int | None = None) -> None:
        if ttl_s:
            self._r.set(key, value, ex=ttl_s)
        else:
            self._r.set(key, value)

    def invalidate(self, key: str) -> None:
        self._r.delete(key)


class ResultCache:
    def __init__(self, redis_url: str | None = None, in_memory: bool | None = None) -> None:
        use_memory = settings.use_in_memory_store if in_memory is None else in_memory
        if use_memory:
            self._backend = _InMemoryCache()
        else:
            try:
                self._backend = _RedisCache(redis_url or settings.redis_url)
                self._backend.get("__healthcheck__")
            except Exception:
                self._backend = _InMemoryCache()

    def get(self, key: str) -> str | None:
        return self._backend.get(key)

    def set(self, key: str, value: str, ttl_s: int | None = 60) -> None:
        self._backend.set(key, value, ttl_s)

    def invalidate(self, key: str) -> None:
        self._backend.invalidate(key)
