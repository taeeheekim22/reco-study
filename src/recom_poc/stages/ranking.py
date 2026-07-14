"""Ranking stage (plan §1/§3): calls the model-serving module for scores.

Feature query here is the serving half of the train/serve skew contract -- the feature names
queried come from `model_server.get_expected_features(model_name)`, which reads the Layer 1
schema DSL (config/schemas.yaml). Whatever that DSL declares for a model is exactly what gets
queried and fed to it (see acceptance criterion 9).
"""
from __future__ import annotations

import time

from recom_poc.dsl import StageConfig
from recom_poc.schemas import Candidate, CandidateSet, RequestContext
from recom_poc.serving.model_server import ModelServer
from recom_poc.stores.feature_store import FeatureStore


class RankingStage:
    name = "ranking"

    def __init__(
        self, feature_store: FeatureStore, model_server: ModelServer, stage_config: StageConfig
    ) -> None:
        self.feature_store = feature_store
        self.model_server = model_server
        self.stage_config = stage_config

    def run(self, candidates: CandidateSet, ctx: RequestContext) -> CandidateSet:
        start = time.monotonic()
        model_name = str(self.stage_config.params.get("model_name", "ranker_v1"))

        feature_names = self.model_server.get_expected_features(model_name)

        scored = []
        for c in candidates.candidates:
            features = self.feature_store.get_ranking_features(c.item_id, feature_names)
            score = self.model_server.score(model_name, features)
            scored.append(Candidate(item_id=c.item_id, score=score, source=c.source, features=features))

        ctx.stage_latencies_ms[self.name] = (time.monotonic() - start) * 1000
        return CandidateSet(candidates=scored, stage_trace=[*candidates.stage_trace, self.name])
