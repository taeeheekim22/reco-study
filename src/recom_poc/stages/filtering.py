"""Filtering stage (plan §1/§3): hard-constraint pre-filter + soft-constraint post-filter.

Out-of-stock/age exclusion is treated as the hard-constraint (pre-filter) case; recently-
purchased exclusion and dedup are the soft/expensive (post-filter) case, per the source doc's
pre/post-filter split (SERVE doc §1 "후보 부족 방지").
"""
from __future__ import annotations

import time

from recom_poc.dsl import StageConfig
from recom_poc.schemas import CandidateSet, RequestContext
from recom_poc.stores.feature_store import FeatureStore


class FilteringStage:
    name = "filtering"

    def __init__(self, feature_store: FeatureStore, stage_config: StageConfig) -> None:
        self.feature_store = feature_store
        self.stage_config = stage_config

    def run(self, candidates: CandidateSet, ctx: RequestContext) -> CandidateSet:
        start = time.monotonic()
        params = self.stage_config.params

        hard_excluded = self.feature_store.out_of_stock_ids() | ctx.exclude_out_of_stock_ids
        if ctx.min_age is not None and ctx.user_age is not None and ctx.user_age < ctx.min_age:
            hard_excluded |= self.feature_store.age_restricted_ids()
        filtered = [c for c in candidates.candidates if c.item_id not in hard_excluded]

        if params.get("exclude_recently_purchased", True):
            filtered = [c for c in filtered if c.item_id not in ctx.recently_purchased_ids]

        if params.get("dedup", True):
            seen: set[str] = set()
            deduped = []
            for c in filtered:
                if c.item_id not in seen:
                    seen.add(c.item_id)
                    deduped.append(c)
            filtered = deduped

        ctx.stage_latencies_ms[self.name] = (time.monotonic() - start) * 1000
        return CandidateSet(candidates=filtered, stage_trace=[*candidates.stage_trace, self.name])
