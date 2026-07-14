"""Offline metrics + gate (plan §3-1: Recall@K/Precision@K/NDCG@K/MAP + gate).

Holdout is one held-out interaction per user (training/data.py), so these metrics reduce to
a standard hit-rate-style evaluation: does the held-out item appear in the top-K ranked list
produced by scoring all items the user hasn't already interacted with?
"""
from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np

from recom_poc.training.train import TrainingRun

ScoreFn = Callable[[dict[str, float]], float]


def ranker_score_fn(ranker, feature_names: list[str]) -> ScoreFn:
    def fn(features: dict[str, float]) -> float:
        x = np.array([[features[f] for f in feature_names]])
        return float(ranker.predict_proba(x)[0][1])

    return fn


def popularity_baseline_score_fn() -> ScoreFn:
    def fn(features: dict[str, float]) -> float:
        return features["popularity_score"]

    return fn


def evaluate(run: TrainingRun, score_fn: ScoreFn, k: int = 10) -> dict[str, float]:
    all_items = run.dataset.catalog.item_ids
    seen_by_user: dict[str, set[str]] = {}
    for inter in run.train_interactions:
        seen_by_user.setdefault(inter.user_id, set()).add(inter.item_id)

    hits = 0
    ndcg_sum = 0.0
    ap_sum = 0.0
    n_eval = 0
    for uid, label_item in run.holdout_label.items():
        seen = seen_by_user.get(uid, set())
        candidates = [iid for iid in all_items if iid not in seen]
        scored = [(iid, score_fn(run.ranking_features[iid])) for iid in candidates]
        scored.sort(key=lambda kv: kv[1], reverse=True)
        top_k = [iid for iid, _ in scored[:k]]

        n_eval += 1
        if label_item in top_k:
            hits += 1
            rank = top_k.index(label_item) + 1
            ndcg_sum += 1.0 / math.log2(rank + 1)
            ap_sum += 1.0 / rank

    n_eval = max(n_eval, 1)
    return {
        f"recall_at_{k}": hits / n_eval,
        f"precision_at_{k}": (hits / n_eval) / k,
        f"ndcg_at_{k}": ndcg_sum / n_eval,
        "map": ap_sum / n_eval,
    }


def evaluate_ranker(run: TrainingRun, k: int = 10) -> dict[str, float]:
    return evaluate(run, ranker_score_fn(run.ranker, run.feature_names), k=k)


def evaluate_baseline(run: TrainingRun, k: int = 10) -> dict[str, float]:
    return evaluate(run, popularity_baseline_score_fn(), k=k)


def passes_gate(
    candidate_metrics: dict[str, float],
    baseline_metrics: dict[str, float],
    gate_metric: str = "recall_at_10",
) -> bool:
    """Concrete stand-in for the source doc's 'N%' gate placeholder (plan §1)."""
    return candidate_metrics.get(gate_metric, 0.0) >= baseline_metrics.get(gate_metric, 0.0)
