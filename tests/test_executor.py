from recom_poc.dsl import load_pipeline_config
from recom_poc.executor import Executor
from recom_poc.schemas import CandidateSet, RequestContext
from recom_poc.serving.model_server import ModelServer
from recom_poc.stores.dsl_cache import DslConfigStore
from recom_poc.stores.model_registry import ModelRegistry


def _build_executor(feature_store, tmp_path, config=None):
    registry = ModelRegistry(tmp_path / "registry.sqlite3")
    model_server = ModelServer(registry)
    return Executor(feature_store, model_server, config=config)


def test_recommend_returns_at_most_k_items(seeded_feature_store, tmp_path):
    fs, _run = seeded_feature_store
    executor = _build_executor(fs, tmp_path)
    result = executor.run(RequestContext(user_id="user_0", k=5))
    assert 0 < len(result.candidates) <= 5


def test_candidate_generation_merges_all_configured_sources(seeded_feature_store, tmp_path):
    fs, _run = seeded_feature_store
    executor = _build_executor(fs, tmp_path)
    # inspect right after candidate_generation + filtering by running only those two stages
    ctx = RequestContext(user_id="user_0", k=50)
    candidates = executor._stages[0].run(CandidateSet(candidates=[]), ctx)  # candidate_generation
    sources = {c.source for c in candidates.candidates}
    assert sources == {"popularity", "item_cf", "mf_ann"}


def test_dsl_only_reconfiguration_changes_executed_stages(seeded_feature_store, tmp_path):
    fs, _run = seeded_feature_store

    full_config = load_pipeline_config()
    executor_full = _build_executor(fs, tmp_path, config=full_config)
    result_full = executor_full.run(RequestContext(user_id="user_0", k=10))

    reduced_config = full_config.model_copy(deep=True)
    for stage in reduced_config.stages:
        if stage.name == "reranking":
            stage.enabled = False
    executor_reduced = _build_executor(fs, tmp_path, config=reduced_config)
    result_reduced = executor_reduced.run(RequestContext(user_id="user_0", k=10))

    assert "reranking" in result_full.stage_trace
    assert "reranking" not in result_reduced.stage_trace


def test_pinned_item_survives_final_truncation(seeded_feature_store, tmp_path):
    """Regression test: the final step must not re-sort by score and undo Post-processing's
    pin-first placement (code review HIGH finding -- executor.py used to call top_k(), which
    re-sorts; it must use truncate() instead)."""
    fs, _run = seeded_feature_store
    full_config = load_pipeline_config()

    baseline_executor = _build_executor(fs, tmp_path, config=full_config)
    baseline_result = baseline_executor.run(RequestContext(user_id="user_0", k=50))
    assert len(baseline_result.candidates) >= 10
    lowest_scored_item = baseline_result.candidates[-1].item_id

    pinned_config = full_config.model_copy(deep=True)
    for stage in pinned_config.stages:
        if stage.name == "postprocessing":
            stage.params["pinned_item_ids"] = [lowest_scored_item]
    pinned_executor = _build_executor(fs, tmp_path, config=pinned_config)
    result = pinned_executor.run(RequestContext(user_id="user_0", k=3))

    assert result.candidates[0].item_id == lowest_scored_item


def test_executor_hot_reloads_pipeline_config_via_dsl_store(seeded_feature_store, tmp_path):
    """DslConfigStore pub/sub: publishing a new pipeline config rebuilds this executor's
    stages live, without constructing a new Executor (SERVE doc §6 hot reload)."""
    fs, _run = seeded_feature_store
    registry = ModelRegistry(tmp_path / "registry.sqlite3")
    model_server = ModelServer(registry)
    dsl_store = DslConfigStore(in_memory=True)
    executor = Executor(fs, model_server, dsl_store=dsl_store)

    result_before = executor.run(RequestContext(user_id="user_0", k=10))
    assert "reranking" in result_before.stage_trace

    reduced_config = load_pipeline_config().model_copy(deep=True)
    for stage in reduced_config.stages:
        if stage.name == "reranking":
            stage.enabled = False
    dsl_store.publish_pipeline_config(reduced_config)

    result_after = executor.run(RequestContext(user_id="user_0", k=10))
    assert "reranking" not in result_after.stage_trace
