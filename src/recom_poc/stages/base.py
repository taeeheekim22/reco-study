"""Stage plugin contract (plan §2-1): every stage implements run(candidates, ctx) -> CandidateSet."""
from __future__ import annotations

from typing import Protocol

from recom_poc.schemas import CandidateSet, RequestContext


class Stage(Protocol):
    name: str

    def run(self, candidates: CandidateSet, ctx: RequestContext) -> CandidateSet: ...
