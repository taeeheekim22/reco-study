"""Result Adapter (plan §2-3): normalizes heterogeneous retriever outputs into CandidateSet.

Retriever raw scores are on incomparable scales (frequency ratio vs co-occurrence ratio vs
inner-product similarity) -- min-max calibration per source makes them comparable before merge,
per the source doc's "Score calibration" responsibility.
"""
from __future__ import annotations

from recom_poc.schemas import Candidate, CandidateSet


def normalize_retriever_output(source: str, raw: list[tuple[str, float]]) -> CandidateSet:
    if not raw:
        return CandidateSet(candidates=[])
    scores = [s for _, s in raw]
    lo, hi = min(scores), max(scores)
    if hi == lo:
        # Degenerate span (single candidate, or all tied): calibrating to 0.0 would make
        # every item from this source automatically lose any merge against another source's
        # candidates. Score them as maximally relevant (1.0) instead.
        candidates = [Candidate(item_id=iid, score=1.0, source=source) for iid, _ in raw]
    else:
        span = hi - lo
        candidates = [
            Candidate(item_id=iid, score=(s - lo) / span, source=source) for iid, s in raw
        ]
    return CandidateSet(candidates=candidates)


def merge(candidate_sets: list[CandidateSet]) -> CandidateSet:
    """Merge normalized CandidateSets from multiple retrievers, keeping the best-scoring
    source per item (retriever adapter boundary, plan §2-3)."""
    best: dict[str, Candidate] = {}
    for cs in candidate_sets:
        for c in cs.candidates:
            existing = best.get(c.item_id)
            if existing is None or c.score > existing.score:
                best[c.item_id] = c
    return CandidateSet(candidates=list(best.values()))
