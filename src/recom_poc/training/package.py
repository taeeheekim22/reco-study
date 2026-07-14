"""Package step (plan §3 Package row): model + schema, fixed runtime guarantee.

The packaged schema is read from the Layer 1 schema DSL (config/schemas.yaml /
dsl.SchemaConfig), not built by hand -- this is what makes the schema DSL the actual source
of truth for what a version's `ModelSchema` should look like, rather than a Python constant.
"""
from __future__ import annotations

from pathlib import Path

import joblib

from recom_poc.dsl import ModelSchema, SchemaConfig, load_schema_config
from recom_poc.training.train import TrainingRun


def package_ranker(
    run: TrainingRun,
    artifacts_dir: str | Path,
    version_hint: str,
    model_name: str = "ranker_v1",
    schema_config: SchemaConfig | None = None,
) -> tuple[str, ModelSchema]:
    artifacts_dir = Path(artifacts_dir)
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = artifacts_dir / f"{model_name}_{version_hint}.joblib"
    joblib.dump(run.ranker, artifact_path)

    schema_config = schema_config or load_schema_config()
    declared = schema_config.get(model_name)
    if declared is None:
        raise ValueError(
            f"no schema declared for model {model_name!r} in the schema DSL "
            "(config/schemas.yaml) -- add one before packaging"
        )
    return str(artifact_path), declared
