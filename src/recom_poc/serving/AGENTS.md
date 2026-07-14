<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-07-14 | Updated: 2026-07-15 -->

# serving

## Purpose

The SERVE-side entrypoints: the gRPC server, the in-process model-serving module (stands in for
a separate Triton service, per plan §1), and the deterministic experiment router.

Originally a FastAPI (REST) app; switched entirely to gRPC to match the source doc's §9-1 ★
recommendation for the serving API. See `explain_kr.md`'s "FastAPI vs gRPC" section at the project
root for the full tradeoff writeup and why the switch happened.

## Key Files

| File | Description |
|------|-------------|
| `grpc_server.py` | `RecommendationServicer` (`Recommend`/`HealthCheck` RPCs) + `create_server()`/`serve()` — warms up the FAISS index and production model at startup, same as the old FastAPI app did; `build_executor()` wires a shared `DslConfigStore` into both `Executor` and `ModelServer` |
| `model_server.py` | `ModelServer.score(model_name, features)` — loads the registry's `production` model (version-keyed cache), validates the persisted `ModelSchema` against the **Layer 1 schema DSL's currently declared** contract for that model name (`dsl.SchemaConfig`, not a hardcoded constant) before using it, falls back to a `popularity_score` heuristic if no valid production model exists. Hot-reloads its schema config live via `DslConfigStore` pub/sub (`on_schema_config_changed`) |
| `router.py` | `assign_variant()` — deterministic hash-based experiment routing (plan §9-7 ★ candidate) |
| `pb/` | Generated gRPC stubs (`recom_poc_pb2.py`, `recom_poc_pb2_grpc.py`) from `proto/recom_poc.proto` — **do not hand-edit**, regenerate via `scripts/gen_proto.py` |

## For AI Agents

### Working In This Directory
- The service contract lives in `proto/recom_poc.proto` (project root), not in this directory.
  To change the request/response shape: edit the `.proto` file, then run
  `uv run python scripts/gen_proto.py` to regenerate `pb/recom_poc_pb2.py` and
  `pb/recom_poc_pb2_grpc.py`. That script also patches a known `grpc_tools.protoc` codegen quirk
  (a bare `import recom_poc_pb2` that breaks once the generated files live in a package) — don't
  bypass it by calling `grpc_tools.protoc` directly, or you'll reintroduce that import bug.
- proto3 scalar fields have no field-presence tracking without wrapper types — `RecommendRequest.k`
  can't distinguish "not set" from "explicitly 0"; `grpc_server.py`'s
  `_validate_and_normalize_k()` treats both as "use the default of 10." Don't try to special-case
  an explicit `k=0` as an error; proto3 makes that indistinguishable from an unset field.
- `ModelServer._get_model()` refuses to serve a model whose persisted signature doesn't match
  the schema DSL's currently declared contract for that model name (logs a warning, returns
  `None`, `score()` falls back to the heuristic) rather than silently mis-feeding features to a
  stale model. This is the skew-detection mechanism, not dead code — a Phase 4 architect review
  flagged the earlier version (which compared against a hardcoded constant) for storing a
  signature nobody ever checked; it's now compared against the live, hot-reloadable schema DSL.
- `build_executor()` accepts optional `feature_store`/`registry`/`dsl_store` params specifically
  so tests can inject an in-memory `FeatureStore`, a `tmp_path`-scoped `ModelRegistry`, and an
  in-memory `DslConfigStore` — always use that injection point in tests instead of hitting the
  real `data/` paths or a real Redis instance.
- If a `DslConfigStore` is passed to `Executor`/`ModelServer`, they cache-aside load their config
  from Redis (falling back to reading the YAML directly the first time) and subscribe to live
  changes -- `cli.py`'s `reload-config` command is how an operator pushes an edited
  `pipeline.yaml`/`schemas.yaml` to all running `serve` processes without restarting them.
- Request validation that Pydantic/FastAPI used to do automatically (`k` bounds, list length
  caps, `user_id` length) is now manual in `_validate_and_normalize_k()`, using
  `context.abort(grpc.StatusCode.INVALID_ARGUMENT, ...)` — a Phase 4 security review originally
  flagged unbounded request fields as a DoS-adjacent issue on the FastAPI version; keep the same
  bounds here.
- Startup warm-up (`executor.warm_up()` + `model_server.warm_up([...])`) exists to move
  FAISS-index-build and joblib-model-load cost out of the first real request — if you add
  another lazily-initialized component, extend the corresponding `warm_up()` method rather than
  letting a new cold-start spike reappear.

### Testing Requirements
- `tests/test_grpc_server.py` spins up a real `grpc.server()` on an ephemeral port
  (`add_insecure_port("localhost:0")`) with injected in-memory/tmp_path stores, and talks to it
  over a real `grpc.insecure_channel` — no Docker Redis needed for this test.
- `tests/test_dsl_cache.py::test_model_server_hot_reloads_schema_config_via_dsl_store` covers
  the skew guard's live-reload path specifically.
- Manual/live verification: `docker compose up -d redis && uv run python scripts/seed_data.py`,
  then `uv run recom-poc serve`, then `grpcurl` or a generated client against `localhost:50051`.
  Try `uv run recom-poc reload-config` after editing `config/pipeline.yaml`/`config/schemas.yaml`
  to see the running server pick up the change without a restart.

## Dependencies

### Internal
- `recom_poc.executor.Executor`
- `recom_poc.stores.feature_store.FeatureStore`, `recom_poc.stores.model_registry.ModelRegistry`
- `recom_poc.stores.dsl_cache.DslConfigStore`
- `recom_poc.schemas.RequestContext`
- `recom_poc.dsl.SchemaConfig`

### External
- `grpcio`, `grpcio-reflection` (server reflection for `grpcurl`/debugging clients)
- `joblib`, `numpy` (model_server.py)

<!-- MANUAL: Any manually added notes below this line are preserved on regeneration -->
