<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-07-14 | Updated: 2026-07-14 -->

# stores

## Purpose

The five persistence layers: online feature/signal store, result cache, model registry, the
DSL config cache/pub-sub, and the DSL config version registry. `feature_store.py`, `cache.py`,
and `dsl_cache.py` all transparently fall back to an in-memory backend when Redis is
unreachable (or `RECOM_POC_USE_IN_MEMORY_STORE=true`), so tests never need Docker.
`dsl_registry.py` is SQLite-backed (like `model_registry.py`), so it needs no such fallback.

## Key Files

| File | Description |
|------|-------------|
| `feature_store.py` | Redis-backed store for popularity/item-cf/MF vectors/item metadata/ranking features. `RANKING_FEATURE_NAMES` here is only this store's own fallback default for unknown items -- the actual training/serving/skew-check contract comes from the Layer 1 schema DSL (`dsl.SchemaConfig`), not this constant |
| `cache.py` | Generic TTL-based result/feature cache, same Redis/in-memory fallback pattern |
| `model_registry.py` | SQLite-backed model registry: `register()`/`promote()`/`get_production()`/`list_versions()`, with `staged`/`production`/`blocked`/`archived` stages. `RegistryEntry.signature` is a `dsl.ModelSchema` (not a separately-defined class) |
| `dsl_cache.py` | `DslConfigStore` -- Redis cache-aside + pub/sub hot reload for both DSL layers (see `config/AGENTS.md`) |
| `dsl_registry.py` | `DslConfigRegistry` -- SQLite version history + rollback for both DSL layers, mirroring `model_registry.py`'s versioning pattern (user-requested: the DSL files should be version-managed the same way models already are) |

## For AI Agents

### Working In This Directory
- The train/serve skew-prevention contract is now driven by the Layer 1 schema DSL
  (`dsl.SchemaConfig`, `config/schemas.yaml`), not a hardcoded constant. `training/train.py`,
  `training/package.py`, and `serving/model_server.py` all read the declared feature list from
  there (via `load_schema_config()` or an injected `SchemaConfig`) — that's what makes the
  contract real rather than aspirational (see
  `tests/test_training_pipeline.py::test_ranking_feature_schema_matches_schema_dsl`).
  `feature_store.RANKING_FEATURE_NAMES` is only a local fallback default now; don't treat it as
  the source of truth when adding a new caller.
- `dsl_cache.py`'s `DslConfigStore` is the only place that should publish DSL changes (via
  `publish_pipeline_config()`/`publish_schema_config()`) — components that just need to *read*
  the current config should use `get_pipeline_config()`/`get_schema_config()` (cache-aside) and
  register `on_*_changed()` callbacks, not publish themselves.
- `dsl_registry.py`'s `rollback()` reactivates an existing version row in place — it never
  deletes or mutates other versions' `content`, and never inserts a duplicate row for the
  target version. Don't "simplify" this into re-registering the old content as a brand-new
  version; the point is that history stays a complete, untouched record you can always trace
  back through (see `list-config-versions` in `cli.py`).
- Only pass a `version_registry` into `DslConfigStore` at the point that actually publishes
  changes (currently `cli.py`'s `reload-config`/`rollback-config`) — `serving/grpc_server.py`'s
  `build_executor()` constructs its `DslConfigStore` without one, since a running server only
  ever reads/subscribes, never publishes.
- `out_of_stock_ids()` / `age_restricted_ids()` scan the full `item_meta` hash on every call
  (no separate index) — fine at PoC scale; if the catalog grows large, add a dedicated
  Redis set instead of scanning.
- `model_registry.py` uses raw parameterized `sqlite3` queries (`?` placeholders) throughout —
  never string-interpolate a value into a query (flagged and confirmed clean in the Phase 4
  security review; keep it that way).
- `ModelRegistry.promote()` demotes the previous `production` version to `archived` before
  promoting the new one — there is intentionally always at most one `production` version per
  model name.

### Testing Requirements
- Always construct stores with `FeatureStore(in_memory=True)`,
  `ModelRegistry(tmp_path / "registry.sqlite3")`, and `DslConfigRegistry(tmp_path / "dsl_registry.sqlite3")`
  in tests — never point tests at the real `data/*.sqlite3` files (those are for
  `uv run recom-poc train/serve/reload-config` only).
- `tests/test_dsl_registry.py` covers version increment/list/rollback in isolation;
  `tests/test_dsl_cache.py`'s `test_publish_pipeline_config_records_version_and_rollback_republishes_live`
  covers the full `DslConfigStore` + `DslConfigRegistry` integration (publish records a
  version, rollback reactivates it and republishes live via pub/sub).

### Common Patterns
- Both `_RedisBackend` and `_InMemoryBackend` (in `feature_store.py`/`cache.py`) implement the
  same small private interface (`hset`/`hget`/`hgetall`/`hdel`/`keys` for feature_store,
  `get`/`set`/`invalidate` for cache) — public methods on `FeatureStore`/`ResultCache` never
  branch on backend type themselves.

## Dependencies

### External
- `redis` (redis-py client)
- `sqlite3` (stdlib)
- `numpy` (vector serialization in `feature_store.py`)

<!-- MANUAL: Any manually added notes below this line are preserved on regeneration -->
