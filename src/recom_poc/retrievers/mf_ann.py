"""MF + ANN retriever (plan §3-1 category ①: user vector -> ANN search over item vectors).

Uses FAISS when available (plan §9-3 ★ candidate); falls back to a brute-force numpy cosine
search behind the same interface if faiss-cpu is unavailable (plan §5 risk mitigation).
"""
from __future__ import annotations

import numpy as np

from recom_poc.schemas import RequestContext
from recom_poc.stores.feature_store import FeatureStore

try:
    import faiss

    _HAS_FAISS = True
except ImportError:  # pragma: no cover - exercised only when faiss-cpu is unavailable
    _HAS_FAISS = False


class MFAnnRetriever:
    name = "mf_ann"

    def __init__(self, feature_store: FeatureStore) -> None:
        self.feature_store = feature_store
        self._index = None
        self._item_ids: list[str] = []
        self._built_for_ids: tuple[str, ...] | None = None

    def _build_index(self) -> None:
        item_ids = self.feature_store.all_item_ids()
        if not item_ids:
            self._index, self._item_ids, self._built_for_ids = None, [], ()
            return
        vectors = np.stack(
            [self.feature_store.get_item_vector(iid) for iid in item_ids]
        ).astype("float32")
        self._item_ids = item_ids
        if _HAS_FAISS:
            index = faiss.IndexFlatIP(vectors.shape[1])
            index.add(vectors)
            self._index = index
        else:
            self._index = vectors
        self._built_for_ids = tuple(item_ids)

    def _ensure_index(self) -> None:
        current_ids = tuple(self.feature_store.all_item_ids())
        if self._built_for_ids != current_ids:
            self._build_index()

    def retrieve(
        self, ctx: RequestContext, top_n: int, excluded_ids: frozenset[str] = frozenset()
    ) -> list[tuple[str, float]]:
        self._ensure_index()
        if self._index is None:
            return []
        user_vec = self.feature_store.get_user_vector(ctx.user_id)
        if user_vec is None:
            return []
        user_vec = user_vec.astype("float32").reshape(1, -1)
        fetch_n = min(top_n + len(excluded_ids), len(self._item_ids))
        if fetch_n == 0:
            return []

        if _HAS_FAISS:
            scores, idxs = self._index.search(user_vec, fetch_n)
            raw = [
                (self._item_ids[i], float(scores[0][pos]))
                for pos, i in enumerate(idxs[0])
                if i != -1
            ]
        else:
            sims = self._index @ user_vec[0]
            top_idx = np.argsort(-sims)[:fetch_n]
            raw = [(self._item_ids[i], float(sims[i])) for i in top_idx]

        return [(iid, s) for iid, s in raw if iid not in excluded_ids][:top_n]
