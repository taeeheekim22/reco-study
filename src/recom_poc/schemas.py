"""Core cross-stage contracts (plan §0/§2-1).

Everything else in the codebase depends on these. Keep this module the single source of
truth for CandidateSet/RequestContext so training and serving never define their own
competing copies of cross-stage shapes.

Model/feature contracts (formerly a `ModelSignature` class defined here) now live in the
Layer 1 schema DSL -- see dsl.py's `ModelSchema`/`SchemaConfig` and config/schemas.yaml.
"""
from __future__ import annotations

import time

from pydantic import BaseModel, Field


class Candidate(BaseModel):
    """One recommendation candidate as it flows through the pipeline.

    Deliberately minimal (item_id + score + source + small feature dict) rather than a
    full item object, per the source doc's explicit CandidateSet design principle.
    """

    item_id: str
    score: float = 0.0
    source: str
    features: dict[str, float] = Field(default_factory=dict)


class CandidateSet(BaseModel):
    """Common currency passed between stages (Candidate Generation -> ... -> Post-processing)."""

    candidates: list[Candidate] = Field(default_factory=list)
    stage_trace: list[str] = Field(default_factory=list)

    def sorted_by_score(self, descending: bool = True) -> "CandidateSet":
        return CandidateSet(
            candidates=sorted(self.candidates, key=lambda c: c.score, reverse=descending),
            stage_trace=list(self.stage_trace),
        )

    def top_k(self, k: int) -> "CandidateSet":
        ordered = self.sorted_by_score()
        return CandidateSet(candidates=ordered.candidates[:k], stage_trace=list(self.stage_trace))

    def truncate(self, k: int) -> "CandidateSet":
        """Slice to k without re-sorting -- use after a stage (e.g. Post-processing) has
        already finalized ordering, so pinned-item placement isn't undone by a re-sort."""
        return CandidateSet(candidates=self.candidates[:k], stage_trace=list(self.stage_trace))

    def item_ids(self) -> set[str]:
        return {c.item_id for c in self.candidates}

    def with_trace(self, stage_name: str) -> "CandidateSet":
        return CandidateSet(
            candidates=list(self.candidates),
            stage_trace=[*self.stage_trace, stage_name],
        )


class RequestContext(BaseModel):
    """Per-request state threaded through the executor (plan §0 RequestContext)."""

    user_id: str
    k: int = 10
    variant: str = "control"
    dsl_params: dict[str, object] = Field(default_factory=dict)
    deadline_at: float = Field(default_factory=lambda: time.monotonic() + 0.2)

    # Hard constraints pushed down to retrievers as pre-filter (plan §1 under-filling defense)
    exclude_out_of_stock_ids: set[str] = Field(default_factory=set)
    min_age: int | None = None
    user_age: int | None = None

    # Soft constraints applied as post-filter
    recently_purchased_ids: set[str] = Field(default_factory=set)

    # observability, filled in as the pipeline runs
    stage_latencies_ms: dict[str, float] = Field(default_factory=dict)
    fallbacks_triggered: list[str] = Field(default_factory=list)

    def remaining_budget_s(self) -> float:
        return max(0.0, self.deadline_at - time.monotonic())


class FeatureVector(BaseModel):
    item_id: str
    values: dict[str, float] = Field(default_factory=dict)
