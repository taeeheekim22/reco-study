"""Orchestrates dataset prep -> train -> validate -> package -> register (plan §4 step 4)."""
from __future__ import annotations

import time

from recom_poc.common.config import settings
from recom_poc.common.logging import get_logger
from recom_poc.dsl import SchemaConfig, load_schema_config
from recom_poc.stores.feature_store import FeatureStore
from recom_poc.stores.model_registry import ModelRegistry, RegistryEntry
from recom_poc.training.data import generate_synthetic_dataset
from recom_poc.training.package import package_ranker
from recom_poc.training.register import register_and_gate
from recom_poc.training.train import RANKER_MODEL_NAME, run_training
from recom_poc.training.validate import evaluate_baseline, evaluate_ranker

logger = get_logger(__name__)


def run_full_training_pipeline(
    feature_store: FeatureStore | None = None,
    registry: ModelRegistry | None = None,
    schema_config: SchemaConfig | None = None,
    seed: int = 42,
) -> RegistryEntry:
    feature_store = feature_store or FeatureStore()
    registry = registry or ModelRegistry(settings.sqlite_path)
    schema_config = schema_config or load_schema_config()

    dataset = generate_synthetic_dataset(seed=seed)
    run = run_training(
        feature_store, dataset, seed=seed, model_name=RANKER_MODEL_NAME, schema_config=schema_config
    )

    candidate_metrics = evaluate_ranker(run, k=10)
    baseline_metrics = evaluate_baseline(run, k=10)

    version_hint = str(int(time.time() * 1000))
    artifact_path, schema = package_ranker(
        run,
        f"{settings.data_dir}/artifacts",
        version_hint,
        model_name=RANKER_MODEL_NAME,
        schema_config=schema_config,
    )

    entry = register_and_gate(
        registry,
        RANKER_MODEL_NAME,
        artifact_path,
        schema,
        candidate_metrics,
        baseline_metrics,
        gate_metric=settings.gate_metric,
    )
    logger.info(
        "training run complete: version=%s stage=%s metrics=%s baseline=%s",
        entry.version,
        entry.stage,
        candidate_metrics,
        baseline_metrics,
    )
    return entry
