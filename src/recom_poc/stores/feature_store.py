"""Feature/signal store (plan §9-4/§9-6): Redis-backed, in-memory fallback for tests.

Backs the precompute+lookup retrievers (popularity, item-cf), MF vectors used to build the
FAISS index, item metadata (stock/age -- used for pre-filter pushdown), and ranking features
queried by the Ranking stage. `RANKING_FEATURE_NAMES` is only this store's own default key set
for the "item not found" fallback; the actual contract used for training/serving/skew-checking
now comes from the Layer 1 schema DSL (dsl.SchemaConfig, config/schemas.yaml) -- callers that
care about a specific model's schema should pass `feature_names` explicitly rather than rely
on this module-level constant.
"""
from __future__ import annotations

import json

import numpy as np

from recom_poc.common.config import settings

RANKING_FEATURE_NAMES = ["popularity_score", "recency_days", "price"]


class _InMemoryBackend:
    def __init__(self) -> None:
        self._h: dict[str, dict[str, str]] = {}

    def hset(self, key: str, field: str, value: str) -> None:
        self._h.setdefault(key, {})[field] = value

    def hget(self, key: str, field: str) -> str | None:
        return self._h.get(key, {}).get(field)

    def hgetall(self, key: str) -> dict[str, str]:
        return dict(self._h.get(key, {}))

    def hdel(self, key: str, field: str) -> None:
        self._h.get(key, {}).pop(field, None)

    def keys(self, pattern_prefix: str) -> list[str]:
        return [k for k in self._h if k.startswith(pattern_prefix)]


class _RedisBackend:
    def __init__(self, url: str) -> None:
        import redis

        self._r = redis.Redis.from_url(url, decode_responses=True)

    def hset(self, key: str, field: str, value: str) -> None:
        self._r.hset(key, field, value)

    def hget(self, key: str, field: str) -> str | None:
        return self._r.hget(key, field)

    def hgetall(self, key: str) -> dict[str, str]:
        return self._r.hgetall(key)

    def hdel(self, key: str, field: str) -> None:
        self._r.hdel(key, field)

    def keys(self, pattern_prefix: str) -> list[str]:
        return [k for k in self._r.scan_iter(match=f"{pattern_prefix}*")]


class FeatureStore:
    def __init__(self, redis_url: str | None = None, in_memory: bool | None = None) -> None:
        use_memory = settings.use_in_memory_store if in_memory is None else in_memory
        if use_memory:
            self._backend = _InMemoryBackend()
        else:
            try:
                self._backend = _RedisBackend(redis_url or settings.redis_url)
                self._backend.hgetall("__healthcheck__")
            except Exception:
                self._backend = _InMemoryBackend()

    # --- popularity (retriever ②) ---
    def set_popularity(self, segment: str, ranked_items: list[tuple[str, float]]) -> None:
        self._backend.hset("popularity", segment, json.dumps(ranked_items))

    def get_popularity_top_n(self, segment: str, n: int) -> list[tuple[str, float]]:
        raw = self._backend.hget("popularity", segment)
        items = json.loads(raw) if raw else []
        return [tuple(i) for i in items[:n]]

    # --- item-item CF neighbors (retriever ②) ---
    def set_item_cf_neighbors(self, item_id: str, neighbors: list[tuple[str, float]]) -> None:
        self._backend.hset("item_cf", item_id, json.dumps(neighbors))

    def get_item_cf_neighbors(self, item_id: str, n: int) -> list[tuple[str, float]]:
        raw = self._backend.hget("item_cf", item_id)
        items = json.loads(raw) if raw else []
        return [tuple(i) for i in items[:n]]

    # --- user recent interactions (used to seed CF/sequential-style lookups) ---
    def set_user_recent_items(self, user_id: str, item_ids: list[str]) -> None:
        self._backend.hset("user_recent", user_id, json.dumps(item_ids))

    def get_user_recent_items(self, user_id: str, n: int = 10) -> list[str]:
        raw = self._backend.hget("user_recent", user_id)
        items = json.loads(raw) if raw else []
        return items[:n]

    # --- MF vectors (retriever ①, backing the FAISS index) ---
    def set_item_vector(self, item_id: str, vector: np.ndarray) -> None:
        self._backend.hset("item_vec", item_id, json.dumps(vector.tolist()))

    def get_item_vector(self, item_id: str) -> np.ndarray | None:
        raw = self._backend.hget("item_vec", item_id)
        return np.array(json.loads(raw), dtype="float32") if raw else None

    def set_user_vector(self, user_id: str, vector: np.ndarray) -> None:
        self._backend.hset("user_vec", user_id, json.dumps(vector.tolist()))

    def get_user_vector(self, user_id: str) -> np.ndarray | None:
        raw = self._backend.hget("user_vec", user_id)
        return np.array(json.loads(raw), dtype="float32") if raw else None

    def all_item_ids(self) -> list[str]:
        return sorted(self._backend.hgetall("item_vec").keys())

    # --- item metadata (used for hard-constraint pre-filter pushdown) ---
    def set_item_metadata(self, item_id: str, metadata: dict) -> None:
        self._backend.hset("item_meta", item_id, json.dumps(metadata))

    def get_item_metadata(self, item_id: str) -> dict:
        raw = self._backend.hget("item_meta", item_id)
        return json.loads(raw) if raw else {}

    def out_of_stock_ids(self) -> set[str]:
        all_meta = self._backend.hgetall("item_meta")
        return {
            item_id
            for item_id, raw in all_meta.items()
            if json.loads(raw).get("out_of_stock", False)
        }

    def age_restricted_ids(self) -> set[str]:
        all_meta = self._backend.hgetall("item_meta")
        return {
            item_id
            for item_id, raw in all_meta.items()
            if json.loads(raw).get("age_restricted", False)
        }

    # --- ranking features (must match RANKING_FEATURE_NAMES / ModelSignature) ---
    def set_ranking_features(self, item_id: str, features: dict[str, float]) -> None:
        self._backend.hset("rank_feat", item_id, json.dumps(features))

    def get_ranking_features(
        self, item_id: str, feature_names: list[str] | None = None
    ) -> dict[str, float]:
        raw = self._backend.hget("rank_feat", item_id)
        if raw:
            return json.loads(raw)
        return dict.fromkeys(feature_names if feature_names is not None else RANKING_FEATURE_NAMES, 0.0)
