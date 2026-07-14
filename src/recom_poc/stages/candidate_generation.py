"""Candidate Generation stage (plan §1/§3): runs retrievers in parallel, merges via adapters.

Under-filling defense (plan §1): over-fetch (top_n * overfetch_factor) absorbs merge/dedup
loss, hard constraints (out-of-stock, age-restriction) are pushed down to retrievers so they
never occupy a retrieval slot, and if every retriever still times out/errors, backfill with
the configured fallback retriever (popularity, per doc's "정적 폴백").
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

from recom_poc.adapters.result_adapter import merge, normalize_retriever_output
from recom_poc.common.logging import get_logger
from recom_poc.dsl import RetrieverConfig, StageConfig
from recom_poc.retrievers.item_cf import ItemCFRetriever
from recom_poc.retrievers.mf_ann import MFAnnRetriever
from recom_poc.retrievers.popularity import PopularityRetriever
from recom_poc.schemas import Candidate, CandidateSet, RequestContext
from recom_poc.stores.feature_store import FeatureStore

logger = get_logger(__name__)


def _compute_hard_excluded_ids(
    feature_store: FeatureStore, ctx: RequestContext
) -> frozenset[str]:
    excluded = set(feature_store.out_of_stock_ids()) | set(ctx.exclude_out_of_stock_ids)
    if ctx.min_age is not None and ctx.user_age is not None and ctx.user_age < ctx.min_age:
        excluded |= feature_store.age_restricted_ids()
    return frozenset(excluded)


def _apply_weight(candidate_set: CandidateSet, weight: float) -> CandidateSet:
    if weight == 1.0:
        return candidate_set
    return CandidateSet(
        candidates=[
            Candidate(item_id=c.item_id, score=c.score * weight, source=c.source, features=c.features)
            for c in candidate_set.candidates
        ],
        stage_trace=list(candidate_set.stage_trace),
    )


class CandidateGenerationStage:
    name = "candidate_generation"

    def __init__(self, feature_store: FeatureStore, stage_config: StageConfig) -> None:
        self.feature_store = feature_store
        self.stage_config = stage_config
        self._registry = {
            "popularity": PopularityRetriever(feature_store),
            "item_cf": ItemCFRetriever(feature_store),
            "mf_ann": MFAnnRetriever(feature_store),
        }

    def warm_up(self) -> None:
        """Build the FAISS index eagerly so the first real request isn't the one paying for
        it (plan §4 latency budget -- avoids a cold-start spike above the p99 target)."""
        for retriever in self._registry.values():
            ensure_index = getattr(retriever, "_ensure_index", None)
            if callable(ensure_index):
                ensure_index()

    def run(self, candidates: CandidateSet, ctx: RequestContext) -> CandidateSet:
        start = time.monotonic()
        params = self.stage_config.params
        top_n = int(params.get("top_n", 200))
        overfetch_factor = max(1, int(params.get("overfetch_factor", 1)))
        fetch_n = top_n * overfetch_factor
        pre_filter_pushdown = bool(params.get("pre_filter_pushdown", True))

        excluded_ids: frozenset[str] = (
            _compute_hard_excluded_ids(self.feature_store, ctx) if pre_filter_pushdown else frozenset()
        )

        retriever_configs = [RetrieverConfig(**r) for r in params.get("retrievers", [])]
        enabled = [rc for rc in retriever_configs if rc.enabled and rc.name in self._registry]

        results: dict[str, list[tuple[str, float]]] = {}
        pool = ThreadPoolExecutor(max_workers=max(1, len(enabled)))
        try:
            futures = {
                pool.submit(
                    self._registry[rc.name].retrieve, ctx, fetch_n, excluded_ids
                ): rc
                for rc in enabled
            }
            for future, rc in futures.items():
                timeout_s = max(0.0, min(rc.timeout_ms / 1000, ctx.remaining_budget_s()))
                try:
                    results[rc.name] = future.result(timeout=timeout_s)
                except Exception:
                    logger.warning("retriever %s failed/timed out, skipping", rc.name)
                    ctx.fallbacks_triggered.append(f"retriever:{rc.name}")
        finally:
            pool.shutdown(wait=False)

        weight_by_name = {rc.name: rc.weight for rc in retriever_configs}
        candidate_sets = [
            _apply_weight(normalize_retriever_output(name, raw), weight_by_name.get(name, 1.0))
            for name, raw in results.items()
        ]
        merged = merge(candidate_sets).top_k(top_n)

        if not merged.candidates:
            fallback_source = params.get("fallback_source", "popularity")
            fallback_retriever = self._registry.get(fallback_source)
            if fallback_retriever is not None:
                raw = fallback_retriever.retrieve(ctx, top_n, excluded_ids)
                merged = normalize_retriever_output(fallback_source, raw)
                ctx.fallbacks_triggered.append("candidate_generation:backfill")

        ctx.stage_latencies_ms[self.name] = (time.monotonic() - start) * 1000
        return merged.with_trace(self.name)
