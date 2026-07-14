"""Train step (plan §3 Train row): popularity/item-cf/MF precompute + ranker model fit.

Popularity, item-cf, and MF vectors are the "사전계산 신호" (precomputed signals) the source
doc describes as flowing straight into the online feature store via a batch pipeline (SERVE
doc §2). The ranker is the one actual *model* that goes through the Model Registry gate
(plan §1 gate row), since that maps to the source doc's "모델을 학습·검증하고 -> 등록" flow.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from recom_poc.dsl import SchemaConfig, load_schema_config
from recom_poc.stores.feature_store import FeatureStore
from recom_poc.training.data import Dataset, Interaction

MF_N_FACTORS = 16
MF_N_ITERS = 10
MF_REG = 0.1
RANKER_MODEL_NAME = "ranker_v1"


@dataclass
class TrainingRun:
    dataset: Dataset
    train_interactions: list[Interaction]
    holdout_label: dict[str, str]
    ranking_features: dict[str, dict[str, float]]
    ranker: Pipeline
    seed: int
    feature_names: list[str]


def _build_popularity(train_interactions: list[Interaction], top_n: int = 100) -> list[tuple[str, float]]:
    counts: dict[str, float] = {}
    for inter in train_interactions:
        weight = 2.0 if inter.event == "purchase" else 1.0
        counts[inter.item_id] = counts.get(inter.item_id, 0.0) + weight
    ranked = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:top_n]
    total = sum(c for _, c in ranked) or 1.0
    return [(iid, c / total) for iid, c in ranked]


def _build_item_cf(train_interactions: list[Interaction], top_n: int = 20) -> dict[str, list[tuple[str, float]]]:
    by_user: dict[str, set[str]] = {}
    for inter in train_interactions:
        by_user.setdefault(inter.user_id, set()).add(inter.item_id)

    co: dict[str, dict[str, int]] = {}
    item_count: dict[str, int] = {}
    for items_set in by_user.values():
        items = list(items_set)
        for iid in items:
            item_count[iid] = item_count.get(iid, 0) + 1
        for i, a in enumerate(items):
            for b in items[i + 1 :]:
                co.setdefault(a, {})[b] = co.setdefault(a, {}).get(b, 0) + 1
                co.setdefault(b, {})[a] = co.setdefault(b, {}).get(a, 0) + 1

    neighbors: dict[str, list[tuple[str, float]]] = {}
    for iid, co_counts in co.items():
        denom = item_count.get(iid, 1)
        scored = sorted(
            ((other, c / denom) for other, c in co_counts.items()), key=lambda kv: kv[1], reverse=True
        )[:top_n]
        neighbors[iid] = scored
    return neighbors


def _train_mf(
    dataset: Dataset, train_interactions: list[Interaction], seed: int
) -> tuple[dict[str, np.ndarray], dict[str, np.ndarray]]:
    item_ids = dataset.catalog.item_ids
    user_ids = dataset.user_ids
    item_index = {iid: i for i, iid in enumerate(item_ids)}
    user_index = {uid: i for i, uid in enumerate(user_ids)}

    R = np.zeros((len(user_ids), len(item_ids)), dtype="float32")
    for inter in train_interactions:
        weight = 2.0 if inter.event == "purchase" else 1.0
        R[user_index[inter.user_id], item_index[inter.item_id]] = weight

    rng = np.random.default_rng(seed)
    U = rng.normal(scale=0.1, size=(len(user_ids), MF_N_FACTORS)).astype("float32")
    reg_I = (MF_REG * np.eye(MF_N_FACTORS)).astype("float32")

    V = rng.normal(scale=0.1, size=(len(item_ids), MF_N_FACTORS)).astype("float32")
    for _ in range(MF_N_ITERS):
        A = V.T @ V + reg_I
        U = R @ V @ np.linalg.inv(A)
        A2 = U.T @ U + reg_I
        V = R.T @ U @ np.linalg.inv(A2)

    user_vectors = {uid: U[user_index[uid]] for uid in user_ids}
    item_vectors = {iid: V[item_index[iid]] for iid in item_ids}
    return user_vectors, item_vectors


def _build_ranking_features(
    dataset: Dataset, popularity_scores: dict[str, float]
) -> dict[str, dict[str, float]]:
    return {
        iid: {
            "popularity_score": popularity_scores.get(iid, 0.0),
            "recency_days": float(dataset.catalog.created_at_days_ago[iid]),
            "price": float(dataset.catalog.price[iid]),
        }
        for iid in dataset.catalog.item_ids
    }


def _train_ranker(
    dataset: Dataset,
    train_interactions: list[Interaction],
    ranking_features: dict[str, dict[str, float]],
    feature_names: list[str],
    seed: int,
) -> Pipeline:
    rng = np.random.default_rng(seed)
    positives = {(i.user_id, i.item_id) for i in train_interactions}
    all_items = dataset.catalog.item_ids

    X, y = [], []
    for uid, iid in positives:
        X.append([ranking_features[iid][f] for f in feature_names])
        y.append(1)
        neg_iid = all_items[rng.integers(len(all_items))]
        tries = 0
        while (uid, neg_iid) in positives and tries < 10:
            neg_iid = all_items[rng.integers(len(all_items))]
            tries += 1
        X.append([ranking_features[neg_iid][f] for f in feature_names])
        y.append(0)

    model = Pipeline([("scaler", StandardScaler()), ("clf", LogisticRegression(max_iter=200))])
    model.fit(np.array(X), np.array(y))
    return model


def run_training(
    feature_store: FeatureStore,
    dataset: Dataset,
    seed: int = 42,
    model_name: str = RANKER_MODEL_NAME,
    schema_config: SchemaConfig | None = None,
) -> TrainingRun:
    """Dataset prep + train (plan §4 implementation steps 4).

    The ranker's feature list comes from the Layer 1 schema DSL (config/schemas.yaml), not a
    hardcoded constant -- so what gets built into the training matrix, written to the feature
    store, and later checked by the serving skew guard are all the same declared list.
    """
    schema_config = schema_config or load_schema_config()
    declared = schema_config.get(model_name)
    if declared is None:
        raise ValueError(
            f"no schema declared for model {model_name!r} in the schema DSL "
            "(config/schemas.yaml) -- add one before training"
        )
    feature_names = list(declared.input_features)

    train_interactions, holdout_label = dataset.train_holdout_split()

    popularity = _build_popularity(train_interactions)
    popularity_scores = dict(popularity)
    item_cf = _build_item_cf(train_interactions)
    user_vectors, item_vectors = _train_mf(dataset, train_interactions, seed)
    ranking_features = _build_ranking_features(dataset, popularity_scores)
    ranker = _train_ranker(dataset, train_interactions, ranking_features, feature_names, seed)

    # write precomputed signals straight to the feature store (batch-pipeline analog, SERVE §2)
    feature_store.set_popularity("all", popularity)
    for iid, neighbors in item_cf.items():
        feature_store.set_item_cf_neighbors(iid, neighbors)
    for uid, vec in user_vectors.items():
        feature_store.set_user_vector(uid, vec)
    for iid, vec in item_vectors.items():
        feature_store.set_item_vector(iid, vec)
    for iid in dataset.catalog.item_ids:
        feature_store.set_item_metadata(
            iid,
            {
                "category": dataset.catalog.category[iid],
                "out_of_stock": iid in dataset.catalog.out_of_stock,
                "age_restricted": iid in dataset.catalog.age_restricted,
                "created_at_days_ago": dataset.catalog.created_at_days_ago[iid],
            },
        )
        feature_store.set_ranking_features(iid, ranking_features[iid])
    for uid in dataset.user_ids:
        recent = [i.item_id for i in sorted(
            [x for x in train_interactions if x.user_id == uid], key=lambda x: x.t
        )][-10:]
        feature_store.set_user_recent_items(uid, recent)

    return TrainingRun(
        dataset=dataset,
        train_interactions=train_interactions,
        holdout_label=holdout_label,
        ranking_features=ranking_features,
        ranker=ranker,
        seed=seed,
        feature_names=feature_names,
    )
