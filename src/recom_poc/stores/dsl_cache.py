"""Redis cache + pub/sub for both DSL layers (SERVE doc §6: "핫 리로드... 캐시 무효화 정책
필요" -- hot reload with a cache invalidation policy), plus SQLite-backed version history and
rollback (stores/dsl_registry.py's DslConfigRegistry) -- the user explicitly asked for the two
DSL files to be version-managed the same way models already are.

Whenever a DSL layer changes, `DslConfigStore.publish_*_config()` writes the new config into
Redis (so any process can cache-aside load the current config without reading the YAML file
directly), publishes a change notification so already-running processes can hot-reload without
a restart, and -- if a `DslConfigRegistry` was supplied -- records an immutable new version.
`rollback_*_config()` reactivates a prior version and republishes it live the same way.
In-memory fallback mirrors the same cache/pub-sub interface for tests: `publish()` calls
registered subscriber callbacks synchronously within the same process (no cross-process
notification, which is inherent to in-memory mode -- only Redis actually fans out to other
processes).
"""
from __future__ import annotations

import threading
from collections.abc import Callable

from recom_poc.common.config import settings
from recom_poc.common.logging import get_logger
from recom_poc.dsl import (
    PipelineConfig,
    SchemaConfig,
    load_pipeline_config,
    load_schema_config,
)
from recom_poc.stores.dsl_registry import LAYER_PIPELINE, LAYER_SCHEMA, DslConfigRegistry

logger = get_logger(__name__)

PIPELINE_CACHE_KEY = "dsl:pipeline:current"
PIPELINE_CHANGE_CHANNEL = "dsl:pipeline:changed"
SCHEMA_CACHE_KEY = "dsl:schema:current"
SCHEMA_CHANGE_CHANNEL = "dsl:schema:changed"


class _InMemoryBackend:
    def __init__(self) -> None:
        self._kv: dict[str, str] = {}
        self._subscribers: dict[str, list[Callable[[str], None]]] = {}

    def set(self, key: str, value: str) -> None:
        self._kv[key] = value

    def get(self, key: str) -> str | None:
        return self._kv.get(key)

    def publish(self, channel: str, message: str) -> None:
        for callback in self._subscribers.get(channel, []):
            callback(message)

    def subscribe(self, channel: str, callback: Callable[[str], None]) -> None:
        self._subscribers.setdefault(channel, []).append(callback)


class _RedisBackend:
    def __init__(self, url: str) -> None:
        import redis

        self._r = redis.Redis.from_url(url, decode_responses=True)
        self._threads: list[threading.Thread] = []

    def set(self, key: str, value: str) -> None:
        self._r.set(key, value)

    def get(self, key: str) -> str | None:
        return self._r.get(key)

    def publish(self, channel: str, message: str) -> None:
        self._r.publish(channel, message)

    def subscribe(self, channel: str, callback: Callable[[str], None]) -> None:
        pubsub = self._r.pubsub()
        pubsub.subscribe(channel)

        def _listen() -> None:
            for message in pubsub.listen():
                if message["type"] == "message":
                    callback(message["data"])

        thread = threading.Thread(target=_listen, daemon=True)
        thread.start()
        self._threads.append(thread)


class DslConfigStore:
    def __init__(
        self,
        redis_url: str | None = None,
        in_memory: bool | None = None,
        version_registry: DslConfigRegistry | None = None,
    ) -> None:
        use_memory = settings.use_in_memory_store if in_memory is None else in_memory
        if use_memory:
            self._backend = _InMemoryBackend()
        else:
            try:
                self._backend = _RedisBackend(redis_url or settings.redis_url)
                self._backend.get("__healthcheck__")
            except Exception:
                self._backend = _InMemoryBackend()
        self.version_registry = version_registry

    # --- Layer 2: pipeline composition DSL ---
    def get_pipeline_config(self, yaml_path: str | None = None) -> PipelineConfig:
        """Cache-aside: Redis cache if present, else load from YAML and populate the cache."""
        raw = self._backend.get(PIPELINE_CACHE_KEY)
        if raw:
            return PipelineConfig.model_validate_json(raw)
        config = load_pipeline_config(yaml_path)
        self._backend.set(PIPELINE_CACHE_KEY, config.model_dump_json())
        return config

    def publish_pipeline_config(self, config: PipelineConfig) -> None:
        """Push a new config: updates the cache, notifies subscribers (hot reload), and -- if
        a version registry is configured -- records an immutable new version."""
        payload = config.model_dump_json()
        self._backend.set(PIPELINE_CACHE_KEY, payload)
        self._backend.publish(PIPELINE_CHANGE_CHANNEL, payload)
        if self.version_registry is not None:
            self.version_registry.register_version(LAYER_PIPELINE, payload)
        logger.info("published pipeline DSL change")

    def rollback_pipeline_config(self, version: int) -> PipelineConfig:
        """Reactivate a prior pipeline DSL version and republish it live."""
        if self.version_registry is None:
            raise ValueError("no version registry configured -- cannot roll back")
        entry = self.version_registry.rollback(LAYER_PIPELINE, version)
        self._backend.set(PIPELINE_CACHE_KEY, entry.content)
        self._backend.publish(PIPELINE_CHANGE_CHANNEL, entry.content)
        logger.info("rolled back pipeline DSL to version %s", version)
        return PipelineConfig.model_validate_json(entry.content)

    def on_pipeline_config_changed(self, callback: Callable[[PipelineConfig], None]) -> None:
        def _handler(message: str) -> None:
            callback(PipelineConfig.model_validate_json(message))

        self._backend.subscribe(PIPELINE_CHANGE_CHANNEL, _handler)

    # --- Layer 1: schema DSL ---
    def get_schema_config(self, yaml_path: str | None = None) -> SchemaConfig:
        raw = self._backend.get(SCHEMA_CACHE_KEY)
        if raw:
            return SchemaConfig.model_validate_json(raw)
        config = load_schema_config(yaml_path)
        self._backend.set(SCHEMA_CACHE_KEY, config.model_dump_json())
        return config

    def publish_schema_config(self, config: SchemaConfig) -> None:
        payload = config.model_dump_json()
        self._backend.set(SCHEMA_CACHE_KEY, payload)
        self._backend.publish(SCHEMA_CHANGE_CHANNEL, payload)
        if self.version_registry is not None:
            self.version_registry.register_version(LAYER_SCHEMA, payload)
        logger.info("published schema DSL change")

    def rollback_schema_config(self, version: int) -> SchemaConfig:
        """Reactivate a prior schema DSL version and republish it live."""
        if self.version_registry is None:
            raise ValueError("no version registry configured -- cannot roll back")
        entry = self.version_registry.rollback(LAYER_SCHEMA, version)
        self._backend.set(SCHEMA_CACHE_KEY, entry.content)
        self._backend.publish(SCHEMA_CHANGE_CHANNEL, entry.content)
        logger.info("rolled back schema DSL to version %s", version)
        return SchemaConfig.model_validate_json(entry.content)

    def on_schema_config_changed(self, callback: Callable[[SchemaConfig], None]) -> None:
        def _handler(message: str) -> None:
            callback(SchemaConfig.model_validate_json(message))

        self._backend.subscribe(SCHEMA_CHANGE_CHANNEL, _handler)
