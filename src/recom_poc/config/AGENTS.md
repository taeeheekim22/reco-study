<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-07-14 | Updated: 2026-07-15 -->

# config

## Purpose

Holds the two DSL layers' default YAML. **Layer 2** (`pipeline.yaml`) is stage/retriever
composition — enable/disable a stage, change `top_n`/retriever weights/timeouts, adjust
re-ranking parameters, all without a code deploy (plan §2-1 / acceptance criterion 5).
**Layer 1** (`schemas.yaml`, added later) is model/feature contracts — what features a model
expects — replacing what used to be a hardcoded `ModelSignature` Python class. See
`explain_kr.md` at the project root for why the two-layer split exists and what
each layer owns.

Both layers can also be cache-aside loaded from Redis and hot-reloaded via pub/sub instead of
read straight from these files at every process start — see `stores/dsl_cache.py`'s
`DslConfigStore`, and `cli.py`'s `reload-config` command for pushing an edited file live.

## Key Files

| File | Description |
|------|-------------|
| `pipeline.yaml` | Layer 2: stage list + params, loaded by `dsl.py`'s `load_pipeline_config()` |
| `schemas.yaml` | Layer 1: model → `{input_features, output_name}` contracts, loaded by `dsl.py`'s `load_schema_config()` |

## For AI Agents

### Working In This Directory
- Every key under a stage's `params` must actually be read somewhere in the corresponding
  `stages/*.py` file — do not add a config key "for later" that nothing consumes (a prior
  review found `pre_filter_pushdown` living under the wrong stage and never read; it's now
  under `candidate_generation.params` and consumed by `stages/candidate_generation.py`).
- `candidate_generation.params.retrievers[].name` must match a key in
  `CandidateGenerationStage._registry` (`popularity`, `item_cf`, `mf_ann`).
- `ranking.params.model_name` must match both the `model_name` argument used by
  `training/pipeline.py`'s registration call (`ranker_v1`) *and* a key declared in
  `schemas.yaml` — `serving/model_server.py` looks up the schema by this exact name.
- Every model referenced by `ranking.params.model_name` in Layer 2 must have a corresponding
  entry in Layer 1 (`schemas.yaml`) — `training/package.py` and `training/train.py` raise a
  clear `ValueError` if a model name has no declared schema, rather than silently training
  against an undeclared feature list.

### Testing Requirements
- `tests/test_executor.py::test_dsl_only_reconfiguration_changes_executed_stages` demonstrates
  editing `pipeline.yaml`'s structure (via `model_copy(deep=True)` in-memory) changes what runs.
- `tests/test_dsl_cache.py` covers cache-aside loading and pub/sub hot reload for both layers.

<!-- MANUAL: Any manually added notes below this line are preserved on regeneration -->
