"""gRPC serving app (plan §9-1 gRPC candidate; replaces the earlier FastAPI app -- see
explain.md's "FastAPI vs gRPC" section for why). Recommend + HealthCheck RPCs.

Note on proto3 scalar defaults: `RecommendRequest.k` has no way to distinguish "field not set"
from "explicitly set to 0" (proto3 scalars don't carry presence without a wrapper type). Both
are treated as "use the default of 10" here, matching the prior FastAPI default. A negative k
*is* distinguishable from unset, so it is rejected outright (matching the old Pydantic
`ge=1` validation), and any k above the max is rejected too.
"""
from __future__ import annotations

import signal
import time
from concurrent import futures

import grpc
from grpc_reflection.v1alpha import reflection

from recom_poc.common.config import settings
from recom_poc.common.logging import get_logger
from recom_poc.executor import Executor
from recom_poc.schemas import RequestContext
from recom_poc.serving.model_server import ModelServer
from recom_poc.serving.pb import recom_poc_pb2, recom_poc_pb2_grpc
from recom_poc.serving.router import assign_variant
from recom_poc.stores.dsl_cache import DslConfigStore
from recom_poc.stores.feature_store import FeatureStore
from recom_poc.stores.model_registry import ModelRegistry

logger = get_logger(__name__)

DEFAULT_K = 10
MAX_K = 100
MAX_USER_ID_LENGTH = 128
MAX_LIST_LENGTH = 1000


def _validate_and_normalize_k(request: recom_poc_pb2.RecommendRequest, context) -> int:
    if not request.user_id or len(request.user_id) > MAX_USER_ID_LENGTH:
        context.abort(grpc.StatusCode.INVALID_ARGUMENT, "user_id must be 1-128 characters")
    if len(request.exclude_out_of_stock_ids) > MAX_LIST_LENGTH:
        context.abort(
            grpc.StatusCode.INVALID_ARGUMENT,
            f"exclude_out_of_stock_ids must have at most {MAX_LIST_LENGTH} entries",
        )
    if len(request.recently_purchased_ids) > MAX_LIST_LENGTH:
        context.abort(
            grpc.StatusCode.INVALID_ARGUMENT,
            f"recently_purchased_ids must have at most {MAX_LIST_LENGTH} entries",
        )
    if request.k < 0:
        context.abort(grpc.StatusCode.INVALID_ARGUMENT, "k must not be negative")
    k = request.k if request.k > 0 else DEFAULT_K
    if k > MAX_K:
        context.abort(grpc.StatusCode.INVALID_ARGUMENT, f"k must be at most {MAX_K}")
    return k


class RecommendationServicer(recom_poc_pb2_grpc.RecommendationServiceServicer):
    def __init__(self, executor: Executor) -> None:
        self.executor = executor

    def Recommend(self, request, context):
        k = _validate_and_normalize_k(request, context)
        start = time.monotonic()
        variant = assign_variant(request.user_id)
        ctx = RequestContext(
            user_id=request.user_id,
            k=k,
            variant=variant,
            exclude_out_of_stock_ids=set(request.exclude_out_of_stock_ids),
            recently_purchased_ids=set(request.recently_purchased_ids),
        )
        result = self.executor.run(ctx)
        total_latency_ms = (time.monotonic() - start) * 1000

        return recom_poc_pb2.RecommendResponse(
            items=[
                recom_poc_pb2.RecommendedItem(item_id=c.item_id, score=c.score, source=c.source)
                for c in result.candidates
            ],
            serving_metadata=recom_poc_pb2.ServingMetadata(
                variant=variant,
                stages_traversed=result.stage_trace,
                stage_latencies_ms=ctx.stage_latencies_ms,
                fallbacks_triggered=ctx.fallbacks_triggered,
                total_latency_ms=total_latency_ms,
            ),
        )

    def HealthCheck(self, request, context):
        return recom_poc_pb2.HealthCheckResponse(status="ok")


def build_executor(
    feature_store: FeatureStore | None = None,
    registry: ModelRegistry | None = None,
    dsl_store: DslConfigStore | None = None,
) -> Executor:
    feature_store = feature_store or FeatureStore()
    registry = registry or ModelRegistry(settings.sqlite_path)
    dsl_store = dsl_store or DslConfigStore()
    model_server = ModelServer(registry, dsl_store=dsl_store)
    executor = Executor(feature_store, model_server, dsl_store=dsl_store)

    ranking_stage_cfg = executor.config.stage("ranking")
    model_names = (
        [str(ranking_stage_cfg.params.get("model_name", "ranker_v1"))]
        if ranking_stage_cfg
        else []
    )
    model_server.warm_up(model_names)
    executor.warm_up()
    return executor


def create_server(
    executor: Executor | None = None,
    feature_store: FeatureStore | None = None,
    registry: ModelRegistry | None = None,
    host: str = "0.0.0.0",
    port: int = 50051,
    max_workers: int = 10,
) -> grpc.Server:
    executor = executor or build_executor(feature_store, registry)
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=max_workers))
    recom_poc_pb2_grpc.add_RecommendationServiceServicer_to_server(
        RecommendationServicer(executor), server
    )

    service_names = (
        recom_poc_pb2.DESCRIPTOR.services_by_name["RecommendationService"].full_name,
        reflection.SERVICE_NAME,
    )
    reflection.enable_server_reflection(service_names, server)

    server.add_insecure_port(f"{host}:{port}")
    return server


def serve(host: str = "0.0.0.0", port: int = 50051) -> None:
    server = create_server(host=host, port=port)
    server.start()
    logger.info("gRPC server listening on %s:%s", host, port)

    def _handle_shutdown(signum: int, _frame: object) -> None:
        logger.info("received signal %s, shutting down gracefully", signum)
        server.stop(grace=5).wait()

    signal.signal(signal.SIGINT, _handle_shutdown)
    signal.signal(signal.SIGTERM, _handle_shutdown)
    server.wait_for_termination()
