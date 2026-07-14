from recom_poc.dsl import ModelSchema, SchemaConfig, load_pipeline_config, load_schema_config
from recom_poc.serving.model_server import ModelServer
from recom_poc.stores.dsl_cache import DslConfigStore
from recom_poc.stores.dsl_registry import DslConfigRegistry
from recom_poc.stores.model_registry import ModelRegistry


def test_pipeline_config_cache_aside_falls_back_to_yaml():
    store = DslConfigStore(in_memory=True)
    from_yaml = load_pipeline_config()

    cached = store.get_pipeline_config()
    assert cached == from_yaml

    # second call should now be served from the (populated) cache, still equal
    assert store.get_pipeline_config() == from_yaml


def test_schema_config_cache_aside_falls_back_to_yaml():
    store = DslConfigStore(in_memory=True)
    from_yaml = load_schema_config()

    cached = store.get_schema_config()
    assert cached == from_yaml


def test_publish_pipeline_config_notifies_subscribers():
    store = DslConfigStore(in_memory=True)
    received = []
    store.on_pipeline_config_changed(received.append)

    config = load_pipeline_config().model_copy(deep=True)
    for stage in config.stages:
        if stage.name == "reranking":
            stage.enabled = False
    store.publish_pipeline_config(config)

    assert len(received) == 1
    assert received[0].stage("reranking").enabled is False
    # cache must reflect the published config too
    assert store.get_pipeline_config().stage("reranking").enabled is False


def test_publish_schema_config_notifies_subscribers():
    store = DslConfigStore(in_memory=True)
    received = []
    store.on_schema_config_changed(received.append)

    new_schema = SchemaConfig(schemas={"ranker_v1": ModelSchema(input_features=["only_one"])})
    store.publish_schema_config(new_schema)

    assert len(received) == 1
    assert received[0].get("ranker_v1").input_features == ["only_one"]
    assert store.get_schema_config().get("ranker_v1").input_features == ["only_one"]


def test_model_server_hot_reloads_schema_config_via_dsl_store(tmp_path):
    """DslConfigStore pub/sub: publishing a schema-DSL change live re-triggers the skew guard
    on this ModelServer's next score() call, without constructing a new ModelServer."""
    registry = ModelRegistry(tmp_path / "registry.sqlite3")
    schema = ModelSchema(input_features=["popularity_score", "recency_days", "price"])
    entry = registry.register(
        "ranker_v1", metrics={"recall_at_10": 0.5}, artifact_path="/tmp/does-not-exist.joblib",
        signature=schema,
    )
    registry.promote("ranker_v1", entry.version)

    dsl_store = DslConfigStore(in_memory=True)
    dsl_store.publish_schema_config(
        SchemaConfig(schemas={"ranker_v1": schema})
    )
    model_server = ModelServer(registry, dsl_store=dsl_store)
    assert model_server.get_expected_features("ranker_v1") == schema.input_features

    # publish a mismatched schema -- score() must fall back to the heuristic, not error
    dsl_store.publish_schema_config(
        SchemaConfig(schemas={"ranker_v1": ModelSchema(input_features=["mismatched"])})
    )
    assert model_server.get_expected_features("ranker_v1") == ["mismatched"]
    assert model_server.score("ranker_v1", {"popularity_score": 0.42}) == 0.42


def test_publish_pipeline_config_records_version_and_rollback_republishes_live(tmp_path):
    """User-requested: the two DSL files must be version-managed and rollback-able, mirroring
    ModelRegistry's versioning pattern."""
    registry = DslConfigRegistry(tmp_path / "dsl_registry.sqlite3")
    store = DslConfigStore(in_memory=True, version_registry=registry)

    original = load_pipeline_config()
    store.publish_pipeline_config(original)

    reranking_off = original.model_copy(deep=True)
    for stage in reranking_off.stages:
        if stage.name == "reranking":
            stage.enabled = False
    store.publish_pipeline_config(reranking_off)

    assert store.get_pipeline_config().stage("reranking").enabled is False
    versions = registry.list_versions("pipeline")
    assert len(versions) == 2
    assert versions[0].is_active is True  # newest (reranking_off) is active

    received = []
    store.on_pipeline_config_changed(received.append)
    rolled_back = store.rollback_pipeline_config(1)

    assert rolled_back.stage("reranking").enabled is True
    assert store.get_pipeline_config().stage("reranking").enabled is True
    assert received[-1].stage("reranking").enabled is True  # subscribers notified of rollback
    # history preserved -- still exactly 2 versions, v1 now active again
    versions_after = registry.list_versions("pipeline")
    assert len(versions_after) == 2
    assert registry.get_active_version("pipeline").version == 1


def test_rollback_schema_config_via_dsl_store(tmp_path):
    registry = DslConfigRegistry(tmp_path / "dsl_registry.sqlite3")
    store = DslConfigStore(in_memory=True, version_registry=registry)

    good = SchemaConfig(schemas={"ranker_v1": ModelSchema(input_features=["a", "b"])})
    bad = SchemaConfig(schemas={"ranker_v1": ModelSchema(input_features=["broken"])})
    store.publish_schema_config(good)
    store.publish_schema_config(bad)
    assert store.get_schema_config().get("ranker_v1").input_features == ["broken"]

    store.rollback_schema_config(1)
    assert store.get_schema_config().get("ranker_v1").input_features == ["a", "b"]
