<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-07-14 | Updated: 2026-07-15 -->

# tests

## Purpose

pytest suite, organized one file per acceptance-criteria cluster from
`docs/design-plan.md` §3, not one file per source module. Every
test uses `FeatureStore(in_memory=True)` and/or `tmp_path`-scoped SQLite so the suite never
requires Docker/Redis.

## Key Files

| File | Description |
|------|-------------|
| `conftest.py` | `seeded_feature_store` fixture — small (30 users/60 items) in-memory dataset + a real `run_training()` pass, shared by stage/retriever tests |
| `test_schemas.py` | `CandidateSet`/`RequestContext` basic contract behavior |
| `test_retrievers.py` | Each retriever in isolation, including the `excluded_ids` pushdown contract |
| `test_executor.py` | End-to-end executor behavior: k-truncation, multi-source merge, DSL-only reconfiguration, and the pinned-item-survives-truncation regression test |
| `test_filtering_fallback.py` | Retriever-failure backfill, out-of-stock/age-restriction hard-constraint pushdown, recently-purchased post-filter |
| `test_training_pipeline.py` | Full training pipeline registration, gate-blocking with controlled metrics, shared ranking-schema assertion |
| `test_scheduler_triggers.py` | Run-lock concurrency + all three retrain trigger types, using a stub `train_fn` |
| `test_grpc_server.py` | Real `grpc.server()` on an ephemeral port, real `grpc.insecure_channel` against `Recommend`/`HealthCheck`, plus request-validation rejection cases |
| `test_dsl_cache.py` | `DslConfigStore` cache-aside loading + pub/sub hot reload for both DSL layers, including the model server's live schema-reload path and the publish-records-version/rollback-republishes-live integration with `DslConfigRegistry` |
| `test_dsl_registry.py` | `DslConfigRegistry` version increment/list/rollback in isolation (SQLite-backed, mirrors `model_registry.py`'s versioning tests) |

## For AI Agents

### Working In This Directory
- Prefer the `seeded_feature_store` fixture over calling `generate_synthetic_dataset()` +
  `run_training()` directly in a new test, unless you specifically need different dataset size
  or a different seed.
- When testing gate behavior, use `register_and_gate()` with hand-crafted metrics dicts (see
  `test_training_pipeline.py::test_gate_blocks_bad_model_and_leaves_production_pointer_unchanged`)
  rather than relying on the real ranker happening to pass/fail — the real ranker's
  pass/fail outcome is data-dependent (see `training/AGENTS.md`) and would make the test flaky.
- When testing retriever timeout/fallback, use a real `time.sleep()`-based slow mock (see
  `_SlowThenReal` in `test_filtering_fallback.py`) rather than mocking `time.monotonic()` —
  `ThreadPoolExecutor`'s real timeout behavior is what's under test.

### Testing Requirements
- Run the whole suite: `uv run pytest -q` (currently 39 tests, all in-memory/tmp_path-scoped).

<!-- MANUAL: Any manually added notes below this line are preserved on regeneration -->
