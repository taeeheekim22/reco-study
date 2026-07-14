import pytest

from recom_poc.stores.feature_store import FeatureStore
from recom_poc.training.data import generate_synthetic_dataset
from recom_poc.training.train import run_training


@pytest.fixture
def seeded_feature_store():
    """Small, fast in-memory-store dataset+training run for stage/retriever unit tests."""
    fs = FeatureStore(in_memory=True)
    dataset = generate_synthetic_dataset(
        n_users=30, n_items=60, interactions_per_user=15, seed=7
    )
    run = run_training(fs, dataset, seed=7)
    return fs, run
