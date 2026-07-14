"""In-process model-serving module (plan §1: stands in for a separate Triton service).

Interface is deliberately narrow (`score(model_name, features) -> float`) so a real Triton/
gRPC client could replace this later without touching stage code -- the adapter boundary the
source doc describes ("모델 기반 컴포넌트는 model id만 받아 공유 모델 서버 호출").

The skew guard now compares a registered version's persisted `ModelSchema` against the
Layer 1 schema DSL's *currently declared* contract for that model name (dsl.SchemaConfig),
not a hardcoded Python constant -- so updating config/schemas.yaml (or publishing a new
schema via DslConfigStore) changes what "matches" without a code change.
"""
from __future__ import annotations

import joblib
import numpy as np

from recom_poc.common.logging import get_logger
from recom_poc.dsl import SchemaConfig, load_schema_config
from recom_poc.stores.dsl_cache import DslConfigStore
from recom_poc.stores.model_registry import ModelRegistry

logger = get_logger(__name__)


class ModelServer:
    def __init__(
        self,
        registry: ModelRegistry,
        schema_config: SchemaConfig | None = None,
        dsl_store: DslConfigStore | None = None,
    ) -> None:
        self.registry = registry
        self.dsl_store = dsl_store
        if schema_config is not None:
            self.schema_config = schema_config
        elif dsl_store is not None:
            self.schema_config = dsl_store.get_schema_config()
        else:
            self.schema_config = load_schema_config()
        self._loaded: dict[str, tuple[int, object]] = {}
        if dsl_store is not None:
            dsl_store.on_schema_config_changed(self.on_schema_config_changed)

    def get_expected_features(self, model_name: str) -> list[str]:
        """Feature names the Layer 1 schema DSL declares for this model, if any."""
        declared = self.schema_config.get(model_name)
        return list(declared.input_features) if declared is not None else []

    def _get_model(self, model_name: str):
        entry = self.registry.get_production(model_name)
        if entry is None:
            return None
        declared = self.schema_config.get(model_name)
        if declared is None or entry.signature.input_features != declared.input_features:
            # Persisted signature disagrees with the currently declared schema DSL contract --
            # this is exactly the train/serve skew the shared-schema contract exists to
            # prevent. Refuse to serve it (fall back to heuristic) rather than silently
            # mis-feeding.
            logger.warning(
                "model %s v%s signature %s != declared schema %s -- skew guard: falling back",
                model_name,
                entry.version,
                entry.signature.input_features,
                declared.input_features if declared else None,
            )
            return None
        cached = self._loaded.get(model_name)
        if cached is not None and cached[0] == entry.version:
            return cached[1]
        model = joblib.load(entry.artifact_path)
        self._loaded[model_name] = (entry.version, model)
        return model

    def score(self, model_name: str, features: dict[str, float]) -> float:
        model = self._get_model(model_name)
        if model is None:
            # heuristic fallback (source doc §3 Ranking failure fallback: "이전 점수/휴리스틱")
            return features.get("popularity_score", 0.0)
        feature_names = self.get_expected_features(model_name)
        x = np.array([[features.get(f, 0.0) for f in feature_names]])
        return float(model.predict_proba(x)[0][1])

    def reload(self) -> None:
        self._loaded.clear()

    def on_schema_config_changed(self, new_schema_config: SchemaConfig) -> None:
        """Hot-reload hook for DslConfigStore pub/sub (see stores/dsl_cache.py)."""
        self.schema_config = new_schema_config
        self.reload()

    def warm_up(self, model_names: list[str]) -> None:
        """Load production models eagerly at startup instead of on the first request."""
        for model_name in model_names:
            self._get_model(model_name)
