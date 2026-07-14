"""Register step (plan §3 Register row / acceptance criteria 6-7): gate-enforced registration.

A model that fails the gate is registered as `blocked` but never promoted -- the serving
model_server keeps using whatever was last `production` (register.py never touches other
versions' stage when the gate fails).
"""
from __future__ import annotations

from recom_poc.dsl import ModelSchema
from recom_poc.stores.model_registry import STAGE_BLOCKED, STAGE_PRODUCTION, STAGE_STAGED, ModelRegistry, RegistryEntry
from recom_poc.training.validate import passes_gate


def register_and_gate(
    registry: ModelRegistry,
    model_name: str,
    artifact_path: str,
    signature: ModelSchema,
    candidate_metrics: dict[str, float],
    baseline_metrics: dict[str, float],
    gate_metric: str = "recall_at_10",
) -> RegistryEntry:
    passed = passes_gate(candidate_metrics, baseline_metrics, gate_metric)
    stage = STAGE_STAGED if passed else STAGE_BLOCKED
    entry = registry.register(model_name, candidate_metrics, artifact_path, signature, stage=stage)
    if passed:
        registry.promote(model_name, entry.version, stage=STAGE_PRODUCTION)
        entry = registry.get_version(model_name, entry.version)
    return entry
