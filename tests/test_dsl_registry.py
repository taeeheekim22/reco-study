from recom_poc.stores.dsl_registry import LAYER_PIPELINE, DslConfigRegistry


def test_register_version_increments_and_activates(tmp_path):
    registry = DslConfigRegistry(tmp_path / "dsl_registry.sqlite3")

    v1 = registry.register_version(LAYER_PIPELINE, '{"stages": []}')
    assert v1.version == 1
    assert v1.is_active is True

    v2 = registry.register_version(LAYER_PIPELINE, '{"stages": ["b"]}')
    assert v2.version == 2
    assert v2.is_active is True
    # registering a new version deactivates the previous one
    assert registry.get_version(LAYER_PIPELINE, 1).is_active is False


def test_list_versions_newest_first(tmp_path):
    registry = DslConfigRegistry(tmp_path / "dsl_registry.sqlite3")
    registry.register_version(LAYER_PIPELINE, "v1-content")
    registry.register_version(LAYER_PIPELINE, "v2-content")
    registry.register_version(LAYER_PIPELINE, "v3-content")

    versions = registry.list_versions(LAYER_PIPELINE)
    assert [v.version for v in versions] == [3, 2, 1]
    assert versions[0].is_active is True
    assert versions[1].is_active is False
    assert versions[2].is_active is False


def test_rollback_reactivates_old_version_without_deleting_history(tmp_path):
    registry = DslConfigRegistry(tmp_path / "dsl_registry.sqlite3")
    registry.register_version(LAYER_PIPELINE, "v1-content")
    registry.register_version(LAYER_PIPELINE, "v2-content")
    registry.register_version(LAYER_PIPELINE, "v3-content")

    rolled_back = registry.rollback(LAYER_PIPELINE, 1)
    assert rolled_back.version == 1
    assert rolled_back.content == "v1-content"
    assert rolled_back.is_active is True

    # exactly one active version, and it's the rolled-back one
    active = registry.get_active_version(LAYER_PIPELINE)
    assert active.version == 1

    # history is untouched -- all 3 versions still exist with their original content
    versions = registry.list_versions(LAYER_PIPELINE)
    assert len(versions) == 3
    assert {v.version: v.content for v in versions} == {
        1: "v1-content",
        2: "v2-content",
        3: "v3-content",
    }


def test_rollback_to_nonexistent_version_raises(tmp_path):
    registry = DslConfigRegistry(tmp_path / "dsl_registry.sqlite3")
    registry.register_version(LAYER_PIPELINE, "v1-content")

    import pytest

    with pytest.raises(ValueError):
        registry.rollback(LAYER_PIPELINE, 999)
