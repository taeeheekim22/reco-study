"""Re-ranking stage (plan §1/§3): new-item boost + category-diversity (MMR-style) re-ordering."""
from __future__ import annotations

import time

from recom_poc.dsl import StageConfig
from recom_poc.schemas import Candidate, CandidateSet, RequestContext
from recom_poc.stores.feature_store import FeatureStore


class ReRankingStage:
    name = "reranking"

    def __init__(self, feature_store: FeatureStore, stage_config: StageConfig) -> None:
        self.feature_store = feature_store
        self.stage_config = stage_config

    def run(self, candidates: CandidateSet, ctx: RequestContext) -> CandidateSet:
        start = time.monotonic()
        params = self.stage_config.params
        new_item_boost = float(params.get("new_item_boost", 0.0))
        diversity_lambda = float(params.get("diversity_lambda", 0.0))

        boosted: list[Candidate] = []
        for c in candidates.candidates:
            meta = self.feature_store.get_item_metadata(c.item_id)
            recency_days = meta.get("created_at_days_ago", 9999)
            boost = new_item_boost if recency_days < 30 else 0.0
            boosted.append(c.model_copy(update={"score": c.score + boost}))
        boosted.sort(key=lambda c: c.score, reverse=True)

        selected: list[Candidate] = []
        used_categories: dict[str, int] = {}
        for c in boosted:
            meta = self.feature_store.get_item_metadata(c.item_id)
            category = meta.get("category", "unknown")
            penalty = diversity_lambda * used_categories.get(category, 0)
            selected.append(c.model_copy(update={"score": c.score - penalty}))
            used_categories[category] = used_categories.get(category, 0) + 1
        selected.sort(key=lambda c: c.score, reverse=True)

        ctx.stage_latencies_ms[self.name] = (time.monotonic() - start) * 1000
        return CandidateSet(candidates=selected, stage_trace=[*candidates.stage_trace, self.name])
