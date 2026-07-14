<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-07-14 | Updated: 2026-07-15 -->

# recom_poc

## Purpose

The `recom_poc` package: core cross-stage contracts, the DSL loader, the in-process executor,
and the CLI, plus subpackages for stages, retrievers, adapters, stores, training, and serving.

This directory's own files (`schemas.py`, `dsl.py`, `executor.py`) are the ones everything else
depends on — read these before touching any subpackage.

## Key Files

| File | Description |
|------|-------------|
| `schemas.py` | `Candidate`/`CandidateSet`/`RequestContext`/`FeatureVector` — the shared contracts every stage, retriever, and the training pipeline build on. `ModelSignature` used to live here; it was removed in favor of the Layer 1 schema DSL (`dsl.ModelSchema`) |
| `dsl.py` | Two-layer DSL: **Layer 2** `PipelineConfig`/`StageConfig`/`RetrieverConfig` + `load_pipeline_config()` (loads `config/pipeline.yaml`); **Layer 1** `ModelSchema`/`SchemaConfig` + `load_schema_config()` (loads `config/schemas.yaml`, replaces the old `ModelSignature` class) |
| `executor.py` | `Executor` — builds stage instances once from a `PipelineConfig` and runs them in order per request |
| `cli.py` | typer commands: `train` / `serve` / `evaluate`, plus DSL ops `reload-config` (push an edited `pipeline.yaml`/`schemas.yaml` live via Redis pub/sub), `list-config-versions {pipeline\|schema}`, `rollback-config {pipeline\|schema} {version}` |
| `__init__.py` | Empty package marker |

## Subdirectories

| Directory | Purpose |
|-----------|---------|
| `config/` | `pipeline.yaml`, the default DSL stage composition (see `config/AGENTS.md`) |
| `stages/` | The 5 SERVE pipeline stages (see `stages/AGENTS.md`) |
| `retrievers/` | Candidate Generation's 3 retriever plugins (see `retrievers/AGENTS.md`) |
| `adapters/` | Result normalization/calibration layer between retrievers and stages (see `adapters/AGENTS.md`) |
| `stores/` | Feature store, cache, model registry (see `stores/AGENTS.md`) |
| `training/` | The TRAIN pipeline: data, train, validate, package, register, scheduler (see `training/AGENTS.md`) |
| `serving/` | FastAPI app, model server, experiment router (see `serving/AGENTS.md`) |
| `common/` | Settings and logging helpers (see `common/AGENTS.md`) |

## For AI Agents

### Working In This Directory
- `schemas.py` is the single source of truth for cross-stage data shapes. If you need a new
  field on `RequestContext` or `Candidate`, add it here — never redeclare a parallel shape in a
  stage or retriever module.
- `Executor` builds stage instances **once** at construction, not per-request (see
  `executor.py`'s docstring) — DSL "hot reload" for this PoC means constructing a new
  `Executor` from an edited `pipeline.yaml`, not live-reloading inside one instance.
- The executor's final step is `candidates.truncate(ctx.k)`, **not** `top_k(ctx.k)` — `top_k`
  re-sorts by score, which would undo Post-processing's pin-first ordering. Do not change this
  back without re-reading `stages/postprocessing.py`'s docstring (this was a real bug found and
  fixed during Phase 4 review).

### Testing Requirements
- `tests/test_schemas.py`, `tests/test_executor.py` cover this level directly.

### Common Patterns
- Every stage/retriever is a plain class implementing a `Protocol` (see `stages/base.py`,
  `retrievers/base.py`) — no ABC inheritance, no metaclasses.

## Dependencies

### Internal
- Every subpackage imports `schemas.py`; most import `dsl.py`'s `StageConfig`/`RetrieverConfig`.

### External
- `pydantic` (schemas), `pyyaml` (dsl loader), `typer` + `uvicorn` (cli)

<!-- MANUAL: Any manually added notes below this line are preserved on regeneration -->
