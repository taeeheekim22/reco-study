"""Synthetic interaction log generator + point-in-time split (plan §1 'Data' decision row).

No access to real Olive Young logs from this PoC environment, so a deterministic synthetic
generator stands in for the LOG dependency. Latent-topic structure gives popularity/CF/MF
retrievers real (non-random) signal to learn from, so offline metrics are meaningful.

Point-in-time split: per user, the last interaction is held out as the eval label and never
seen during training -- the doc's leakage-prevention principle (§3-1 데이터셋 준비), applied at
PoC scale rather than via a full point-in-time feature join.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

N_TOPICS = 8
CATEGORIES = ["beauty", "electronics", "food", "home", "fashion"]


@dataclass
class Catalog:
    item_ids: list[str]
    category: dict[str, str]
    price: dict[str, float]
    created_at_days_ago: dict[str, int]
    out_of_stock: set[str]
    age_restricted: set[str]
    topic_vectors: dict[str, np.ndarray]


@dataclass
class Interaction:
    user_id: str
    item_id: str
    event: str  # "click" | "purchase"
    t: int  # sequence index; higher = more recent


@dataclass
class Dataset:
    catalog: Catalog
    interactions: list[Interaction]
    user_ids: list[str]
    user_topic_vectors: dict[str, np.ndarray] = field(default_factory=dict)

    def train_holdout_split(self) -> tuple[list[Interaction], dict[str, str]]:
        """Per-user: hold out the single most recent interaction as the eval label."""
        by_user: dict[str, list[Interaction]] = {}
        for inter in self.interactions:
            by_user.setdefault(inter.user_id, []).append(inter)

        train: list[Interaction] = []
        holdout_label: dict[str, str] = {}
        for user_id, inters in by_user.items():
            inters_sorted = sorted(inters, key=lambda i: i.t)
            if len(inters_sorted) < 2:
                train.extend(inters_sorted)
                continue
            *rest, last = inters_sorted
            train.extend(rest)
            holdout_label[user_id] = last.item_id
        return train, holdout_label


def generate_synthetic_dataset(
    n_users: int = 150,
    n_items: int = 300,
    interactions_per_user: int = 30,
    seed: int = 42,
) -> Dataset:
    rng = np.random.default_rng(seed)

    item_ids = [f"item_{i}" for i in range(n_items)]
    category = {iid: CATEGORIES[i % len(CATEGORIES)] for i, iid in enumerate(item_ids)}
    price = {iid: round(float(rng.uniform(5, 200)), 2) for iid in item_ids}
    created_at_days_ago = {iid: int(rng.integers(0, 365)) for iid in item_ids}
    # ~5% of catalog out of stock, deterministic given seed
    out_of_stock = set(rng.choice(item_ids, size=max(1, n_items // 20), replace=False))
    # ~8% age-restricted (e.g. alcohol-based/adult skincare actives), deterministic given seed
    in_stock_items = [iid for iid in item_ids if iid not in out_of_stock]
    age_restricted = set(
        rng.choice(in_stock_items, size=max(1, len(in_stock_items) // 12), replace=False)
    )
    topic_vectors = {
        iid: rng.normal(size=N_TOPICS).astype("float32") for iid in item_ids
    }

    user_ids = [f"user_{u}" for u in range(n_users)]
    user_topic_vectors = {
        uid: rng.normal(size=N_TOPICS).astype("float32") for uid in user_ids
    }

    # popularity bias so some items are globally more likely regardless of topic match
    popularity_bias = rng.exponential(scale=1.0, size=n_items)

    interactions: list[Interaction] = []
    t = 0
    for uid in user_ids:
        u_vec = user_topic_vectors[uid]
        affinities = np.array(
            [np.dot(u_vec, topic_vectors[iid]) for iid in item_ids]
        ) + popularity_bias
        # exclude out-of-stock items from ever being interacted with
        for idx, iid in enumerate(item_ids):
            if iid in out_of_stock:
                affinities[idx] = -np.inf
        probs = np.exp(affinities - affinities.max())
        probs = probs / probs.sum()
        chosen = rng.choice(
            len(item_ids), size=min(interactions_per_user, n_items), replace=False, p=probs
        )
        for idx in chosen:
            event = "purchase" if rng.random() < 0.2 else "click"
            interactions.append(Interaction(user_id=uid, item_id=item_ids[idx], event=event, t=t))
            t += 1

    catalog = Catalog(
        item_ids=item_ids,
        category=category,
        price=price,
        created_at_days_ago=created_at_days_ago,
        out_of_stock=out_of_stock,
        age_restricted=age_restricted,
        topic_vectors=topic_vectors,
    )
    return Dataset(
        catalog=catalog,
        interactions=interactions,
        user_ids=user_ids,
        user_topic_vectors=user_topic_vectors,
    )
