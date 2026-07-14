"""Popularity retriever (plan §3-1 category ②: precompute + KV lookup, no inference)."""
from __future__ import annotations

from recom_poc.schemas import RequestContext
from recom_poc.stores.feature_store import FeatureStore


class PopularityRetriever:
    name = "popularity"

    def __init__(self, feature_store: FeatureStore) -> None:
        self.feature_store = feature_store

    def retrieve(
        self, ctx: RequestContext, top_n: int, excluded_ids: frozenset[str] = frozenset()
    ) -> list[tuple[str, float]]:
        raw = self.feature_store.get_popularity_top_n("all", top_n + len(excluded_ids))
        return [(iid, s) for iid, s in raw if iid not in excluded_ids][:top_n]
