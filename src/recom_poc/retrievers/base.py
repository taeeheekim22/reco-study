"""Retriever plugin contract (plan §2-1). Each retriever returns raw (item_id, raw_score)
pairs in whatever scale is natural for its source; adapters/result_adapter.py normalizes.
"""
from __future__ import annotations

from typing import Protocol

from recom_poc.schemas import RequestContext


class Retriever(Protocol):
    name: str

    def retrieve(
        self, ctx: RequestContext, top_n: int, excluded_ids: frozenset[str] = frozenset()
    ) -> list[tuple[str, float]]: ...
