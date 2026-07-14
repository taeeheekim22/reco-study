"""Item-CF retriever (plan §3-1 category ②: neighbor lookup, no inference)."""
from __future__ import annotations

from recom_poc.schemas import RequestContext
from recom_poc.stores.feature_store import FeatureStore


class ItemCFRetriever:
    name = "item_cf"

    def __init__(self, feature_store: FeatureStore) -> None:
        self.feature_store = feature_store

    def retrieve(
        self, ctx: RequestContext, top_n: int, excluded_ids: frozenset[str] = frozenset()
    ) -> list[tuple[str, float]]:
        recent_items = self.feature_store.get_user_recent_items(ctx.user_id, n=5)
        fetch_n = top_n + len(excluded_ids)
        agg: dict[str, float] = {}
        for seed_item in recent_items:
            for neighbor_id, score in self.feature_store.get_item_cf_neighbors(seed_item, fetch_n):
                if neighbor_id in excluded_ids:
                    continue
                agg[neighbor_id] = agg.get(neighbor_id, 0.0) + score
        return sorted(agg.items(), key=lambda kv: kv[1], reverse=True)[:top_n]
