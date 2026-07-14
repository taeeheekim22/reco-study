from concurrent import futures

import grpc
import pytest

from recom_poc.serving.grpc_server import RecommendationServicer, build_executor
from recom_poc.serving.pb import recom_poc_pb2, recom_poc_pb2_grpc
from recom_poc.stores.feature_store import FeatureStore
from recom_poc.stores.model_registry import ModelRegistry
from recom_poc.training.pipeline import run_full_training_pipeline


@pytest.fixture
def grpc_channel(tmp_path):
    fs = FeatureStore(in_memory=True)
    registry = ModelRegistry(tmp_path / "registry.sqlite3")
    run_full_training_pipeline(feature_store=fs, registry=registry, seed=3)

    executor = build_executor(feature_store=fs, registry=registry)
    pool = futures.ThreadPoolExecutor(max_workers=4)
    server = grpc.server(pool)
    recom_poc_pb2_grpc.add_RecommendationServiceServicer_to_server(
        RecommendationServicer(executor), server
    )
    port = server.add_insecure_port("localhost:0")
    server.start()

    channel = grpc.insecure_channel(f"localhost:{port}")
    try:
        yield channel
    finally:
        channel.close()
        server.stop(grace=0).wait(timeout=5)
        pool.shutdown(wait=True)


def test_recommend_returns_populated_response(grpc_channel):
    """Acceptance criterion 1 (+10, API half): populated Recommend response contract."""
    stub = recom_poc_pb2_grpc.RecommendationServiceStub(grpc_channel)
    response = stub.Recommend(recom_poc_pb2.RecommendRequest(user_id="user_0", k=10))

    assert 0 < len(response.items) <= 10
    assert response.serving_metadata.variant in {"control", "treatment"}
    assert "candidate_generation" in response.serving_metadata.stages_traversed


def test_healthcheck(grpc_channel):
    stub = recom_poc_pb2_grpc.RecommendationServiceStub(grpc_channel)
    response = stub.HealthCheck(recom_poc_pb2.HealthCheckRequest())
    assert response.status == "ok"


def test_k_above_max_rejected(grpc_channel):
    stub = recom_poc_pb2_grpc.RecommendationServiceStub(grpc_channel)
    with pytest.raises(grpc.RpcError) as exc_info:
        stub.Recommend(recom_poc_pb2.RecommendRequest(user_id="user_0", k=1000))
    assert exc_info.value.code() == grpc.StatusCode.INVALID_ARGUMENT


def test_empty_user_id_rejected(grpc_channel):
    stub = recom_poc_pb2_grpc.RecommendationServiceStub(grpc_channel)
    with pytest.raises(grpc.RpcError) as exc_info:
        stub.Recommend(recom_poc_pb2.RecommendRequest(user_id="", k=10))
    assert exc_info.value.code() == grpc.StatusCode.INVALID_ARGUMENT


def test_negative_k_rejected(grpc_channel):
    """Regression test: negative k is distinguishable from proto3's unset-vs-zero ambiguity
    and must be rejected outright (matching the old Pydantic ge=1 validation), not silently
    coerced to the default -- a Phase 4 review finding."""
    stub = recom_poc_pb2_grpc.RecommendationServiceStub(grpc_channel)
    with pytest.raises(grpc.RpcError) as exc_info:
        stub.Recommend(recom_poc_pb2.RecommendRequest(user_id="user_0", k=-5))
    assert exc_info.value.code() == grpc.StatusCode.INVALID_ARGUMENT


def test_unset_k_defaults_to_ten(grpc_channel):
    """proto3 can't distinguish 'k not set' from 'k=0' -- both must fall back to the default."""
    stub = recom_poc_pb2_grpc.RecommendationServiceStub(grpc_channel)
    response = stub.Recommend(recom_poc_pb2.RecommendRequest(user_id="user_0"))
    assert 0 < len(response.items) <= 10
