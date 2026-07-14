"""In-process executor (plan §0/§2-2): assembles the DSL-configured stage chain and runs it.

Stage instances are built once from the given PipelineConfig (not per-request). If a
`DslConfigStore` is supplied, the executor cache-aside loads the Layer 2 pipeline config from
Redis at startup and re-subscribes to live change notifications, so a `publish_pipeline_config()`
call anywhere rebuilds this executor's stages without a restart (SERVE doc §6 hot reload). Without
a store, an explicit `config` or the on-disk pipeline.yaml is used, and there's no live reload --
construct a new Executor to pick up an edited file, same as before.
"""
from __future__ import annotations

from recom_poc.dsl import PipelineConfig, load_pipeline_config
from recom_poc.schemas import CandidateSet, RequestContext
from recom_poc.serving.model_server import ModelServer
from recom_poc.stages.candidate_generation import CandidateGenerationStage
from recom_poc.stages.filtering import FilteringStage
from recom_poc.stages.postprocessing import PostProcessingStage
from recom_poc.stages.ranking import RankingStage
from recom_poc.stages.reranking import ReRankingStage
from recom_poc.stores.dsl_cache import DslConfigStore
from recom_poc.stores.feature_store import FeatureStore


class Executor:
    def __init__(
        self,
        feature_store: FeatureStore,
        model_server: ModelServer,
        config: PipelineConfig | None = None,
        dsl_store: DslConfigStore | None = None,
    ) -> None:
        self.feature_store = feature_store
        self.model_server = model_server
        self.dsl_store = dsl_store
        if config is not None:
            self.config = config
        elif dsl_store is not None:
            self.config = dsl_store.get_pipeline_config()
        else:
            self.config = load_pipeline_config()
        self._stages = self._build_stages()
        if dsl_store is not None:
            dsl_store.on_pipeline_config_changed(self._on_config_changed)

    def _on_config_changed(self, new_config: PipelineConfig) -> None:
        self.config = new_config
        self._stages = self._build_stages()

    def _build_stages(self) -> list:
        builders = {
            "candidate_generation": lambda cfg: CandidateGenerationStage(self.feature_store, cfg),
            "filtering": lambda cfg: FilteringStage(self.feature_store, cfg),
            "ranking": lambda cfg: RankingStage(self.feature_store, self.model_server, cfg),
            "reranking": lambda cfg: ReRankingStage(self.feature_store, cfg),
            "postprocessing": lambda cfg: PostProcessingStage(cfg),
        }
        stages = []
        for stage_cfg in self.config.stages:
            if not stage_cfg.enabled:
                continue
            builder = builders.get(stage_cfg.name)
            if builder is not None:
                stages.append(builder(stage_cfg))
        return stages

    def warm_up(self) -> None:
        for stage in self._stages:
            warm_up = getattr(stage, "warm_up", None)
            if callable(warm_up):
                warm_up()

    def run(self, ctx: RequestContext) -> CandidateSet:
        candidates = CandidateSet(candidates=[])
        for stage in self._stages:
            candidates = stage.run(candidates, ctx)
        # Post-processing (if enabled) already finalizes order + truncates to k, preserving
        # pin placement; truncate() here is only a safety net if it was disabled via DSL --
        # it must not re-sort, or it would undo Post-processing's pin-first ordering.
        return candidates.truncate(ctx.k)
