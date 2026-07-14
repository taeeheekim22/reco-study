"""Post-processing stage (plan §1/§3): pin/block lists, fixed slots (business rules)."""
from __future__ import annotations

import time

from recom_poc.dsl import StageConfig
from recom_poc.schemas import CandidateSet, RequestContext


class PostProcessingStage:
    name = "postprocessing"

    def __init__(self, stage_config: StageConfig) -> None:
        self.stage_config = stage_config

    def run(self, candidates: CandidateSet, ctx: RequestContext) -> CandidateSet:
        start = time.monotonic()
        params = self.stage_config.params
        blocked = set(params.get("blocked_item_ids", []))
        pinned = list(params.get("pinned_item_ids", []))

        filtered = [c for c in candidates.candidates if c.item_id not in blocked]
        pinned_candidates = sorted(
            (c for c in filtered if c.item_id in pinned),
            key=lambda c: pinned.index(c.item_id),
        )
        rest = [c for c in filtered if c.item_id not in pinned]
        # Truncate to k here (not re-sorted downstream) so pinned/fixed-slot placement
        # survives -- see executor.py's final truncate() vs. top_k() note.
        result_candidates = (pinned_candidates + rest)[: ctx.k]

        ctx.stage_latencies_ms[self.name] = (time.monotonic() - start) * 1000
        return CandidateSet(
            candidates=result_candidates, stage_trace=[*candidates.stage_trace, self.name]
        )
