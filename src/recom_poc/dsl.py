"""DSL config model + loader -- two layers (plan §2-1 'new combinations via config, no code
deploy', extended to replace the old ModelSignature class with a declarative schema layer):

- Layer 1 (schema DSL, config/schemas.yaml -> SchemaConfig): model/feature contracts -- what
  features a model expects. This is the single declarative source of truth for the train/serve
  skew guard (see serving/model_server.py), replacing the old ModelSignature Python class.
- Layer 2 (pipeline DSL, config/pipeline.yaml -> PipelineConfig): stage/retriever composition,
  unchanged from before. Stage combinations are edited here without a code deploy -- see
  acceptance criterion 5 / test_executor.py.

Both layers can be cache-aside loaded from Redis and hot-reloaded via pub/sub -- see
stores/dsl_cache.py's DslConfigStore.
"""
from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field

DEFAULT_CONFIG_PATH = Path(__file__).parent / "config" / "pipeline.yaml"
DEFAULT_SCHEMA_CONFIG_PATH = Path(__file__).parent / "config" / "schemas.yaml"


class RetrieverConfig(BaseModel):
    name: str
    weight: float = 1.0
    timeout_ms: int = 100
    enabled: bool = True


class StageConfig(BaseModel):
    name: str
    enabled: bool = True
    params: dict[str, object] = Field(default_factory=dict)


class PipelineConfig(BaseModel):
    stages: list[StageConfig]

    def stage(self, name: str) -> StageConfig | None:
        return next((s for s in self.stages if s.name == name), None)

    def retrievers(self) -> list[RetrieverConfig]:
        cg = self.stage("candidate_generation")
        if cg is None:
            return []
        raw = cg.params.get("retrievers", [])
        return [RetrieverConfig(**r) for r in raw]

    def enabled_stage_names(self) -> list[str]:
        return [s.name for s in self.stages if s.enabled]


def load_pipeline_config(path: str | Path | None = None) -> PipelineConfig:
    config_path = Path(path) if path else DEFAULT_CONFIG_PATH
    with open(config_path) as f:
        raw = yaml.safe_load(f)
    return PipelineConfig(stages=[StageConfig(**s) for s in raw["pipeline"]["stages"]])


class ModelSchema(BaseModel):
    """Layer 1 entry: a model's expected input/output contract (plan's former ModelSignature).

    `input_features` must equal exactly what the serving Ranking stage queries from the
    feature store for the same model id -- this is the skew-prevention contract, now declared
    here instead of duplicated as a Python constant or built by hand in package.py.
    """

    input_features: list[str]
    output_name: str = "score"


class SchemaConfig(BaseModel):
    schemas: dict[str, ModelSchema]

    def get(self, model_name: str) -> ModelSchema | None:
        return self.schemas.get(model_name)


def load_schema_config(path: str | Path | None = None) -> SchemaConfig:
    config_path = Path(path) if path else DEFAULT_SCHEMA_CONFIG_PATH
    with open(config_path) as f:
        raw = yaml.safe_load(f)
    return SchemaConfig(schemas={name: ModelSchema(**spec) for name, spec in raw["schemas"].items()})
