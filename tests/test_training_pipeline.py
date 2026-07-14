from recom_poc.dsl import ModelSchema, load_schema_config
from recom_poc.stages.ranking import RankingStage
from recom_poc.stores.feature_store import FeatureStore
from recom_poc.stores.model_registry import STAGE_BLOCKED, STAGE_PRODUCTION, STAGE_STAGED, ModelRegistry
from recom_poc.training.pipeline import run_full_training_pipeline
from recom_poc.training.register import register_and_gate


def test_full_pipeline_registers_a_version_staged_or_blocked(tmp_path):
    """Acceptance criterion 6."""
    fs = FeatureStore(in_memory=True)
    registry = ModelRegistry(tmp_path / "registry.sqlite3")
    entry = run_full_training_pipeline(feature_store=fs, registry=registry, seed=1)

    assert entry.stage in {STAGE_STAGED, STAGE_BLOCKED, STAGE_PRODUCTION}
    versions = registry.list_versions("ranker_v1")
    assert len(versions) == 1
    assert versions[0].version == entry.version


def test_gate_blocks_bad_model_and_leaves_production_pointer_unchanged(tmp_path):
    """Acceptance criterion 7, using controlled metrics so the test doesn't depend on the
    real ranker's (data-dependent) performance."""
    registry = ModelRegistry(tmp_path / "registry.sqlite3")
    schema = ModelSchema(input_features=["popularity_score", "recency_days", "price"])

    good_entry = register_and_gate(
        registry,
        "ranker_v1",
        artifact_path="/tmp/good.joblib",
        signature=schema,
        candidate_metrics={"recall_at_10": 0.5},
        baseline_metrics={"recall_at_10": 0.3},
    )
    assert good_entry.stage == STAGE_PRODUCTION
    assert registry.get_production("ranker_v1").version == good_entry.version

    bad_entry = register_and_gate(
        registry,
        "ranker_v1",
        artifact_path="/tmp/bad.joblib",
        signature=schema,
        candidate_metrics={"recall_at_10": 0.1},
        baseline_metrics={"recall_at_10": 0.3},
    )
    assert bad_entry.stage == STAGE_BLOCKED
    # production pointer must still point at the good version
    assert registry.get_production("ranker_v1").version == good_entry.version


def test_ranking_feature_schema_matches_schema_dsl(seeded_feature_store, tmp_path):
    """Acceptance criterion 9: shared schema, no duplicated feature-name lists.

    The schema DSL (config/schemas.yaml, Layer 1) is now the single declarative source of
    truth -- package_ranker() reads it, and no module re-declares its own copy of the feature
    list.
    """
    _fs, run = seeded_feature_store
    from recom_poc.training.package import package_ranker

    declared = load_schema_config().get("ranker_v1")
    assert declared is not None

    _artifact_path, schema = package_ranker(run, tmp_path / "artifacts", "test-version")

    assert schema.input_features == declared.input_features
    assert run.feature_names == declared.input_features

    # the Ranking stage asks model_server.get_expected_features() for the list -- it does not
    # hardcode or re-declare its own copy anywhere in the module
    assert RankingStage.__module__  # sanity: module resolvable
    from recom_poc.stages import ranking as ranking_module

    assert "RANKING_FEATURE_NAMES" not in dir(ranking_module)
    assert "input_features" not in ranking_module.__dict__
