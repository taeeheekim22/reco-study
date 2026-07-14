<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-07-14 | Updated: 2026-07-15 -->

# training

## Purpose

The TRAIN pipeline: synthetic data → train (popularity/item-cf/MF precompute + ranker fit) →
validate (offline metrics + gate) → package (joblib artifact + `ModelSchema`) → register
(SQLite, gate-enforced) → scheduler (cron/data-freshness/perf-degradation triggers). Only the
ranker goes through the Model Registry gate; popularity/item-cf/MF are precomputed signals
written straight to the feature store (matching the source doc's "배치 파이프라인" distinction
between "모델" and "사전계산 신호").

The ranker's feature list is no longer a hardcoded Python constant -- `run_training()` and
`package_ranker()` both read it from the Layer 1 schema DSL (`dsl.load_schema_config()` /
`config/schemas.yaml`). See `explain_kr.md` for why this replaced the old
`ModelSignature` class.

## Key Files

| File | Description |
|------|-------------|
| `data.py` | `generate_synthetic_dataset()` — deterministic synthetic catalog + interactions (latent-topic structure + popularity bias so retrievers have real signal); `Dataset.train_holdout_split()` — per-user, holds out the single most recent interaction as the eval label |
| `train.py` | Builds popularity/item-cf tables + MF vectors (numpy-based ALS-style alternating ridge regression) and fits the ranker (`sklearn` `Pipeline(StandardScaler, LogisticRegression)`); writes all precomputed signals to the feature store |
| `validate.py` | Recall@K/Precision@K/NDCG@K/MAP (hit-rate-style, since holdout is one item per user) + `passes_gate()` — concrete stand-in for the source doc's "N%" gate placeholder (candidate must beat the popularity baseline) |
| `package.py` | Writes the ranker to a joblib artifact + returns its `ModelSchema` as declared in the Layer 1 schema DSL (`dsl.load_schema_config()`) |
| `register.py` | `register_and_gate()` — registers `staged` or `blocked` per the gate result, promotes to `production` only on pass, never touches other versions' stage on failure |
| `pipeline.py` | `run_full_training_pipeline()` — orchestrates all of the above end to end |
| `scheduler.py` | `RetrainScheduler` — cron/data-freshness/perf-degradation triggers, all funneling through one non-blocking run-lock |

## For AI Agents

### Working In This Directory
- `data.py`'s `generate_synthetic_dataset()` draws from one `numpy.random.default_rng(seed)` in
  a fixed order (catalog fields → age-restriction → topic vectors → user vectors → popularity
  bias → interactions). Adding a new `rng.*` call anywhere in that sequence shifts every
  downstream draw for a given seed — expect trained-model metrics to change even though nothing
  about the model itself changed. This is expected, not a bug; don't chase "why did recall
  change" without checking for an inserted/removed rng call first.
- The ranker only sees whatever `config/schemas.yaml` declares for `ranker_v1`
  (`popularity_score`, `recency_days`, `price` by default) — it has **no personalization
  signal**. It will often roughly tie or slightly lose to the
  popularity baseline; that's a real, expected property of the current feature set, not a
  training bug. The gate correctly blocks it when that happens (see `pipeline.py`'s log output).
- `_train_mf()` in `train.py` is a vectorized closed-form alternating ridge regression
  (`U = R @ V @ inv(VᵀV + λI)`, then `V = Rᵀ @ U @ inv(UᵀU + λI)`), not a per-user/per-item loop
  — this was checked for correctness in Phase 4 code review.

### Testing Requirements
- `tests/test_training_pipeline.py` covers the full pipeline (criterion 6), gate blocking
  behavior with controlled metrics rather than the real (data-dependent) ranker performance
  (criterion 7), and the shared-schema assertion (criterion 9).
- `tests/test_scheduler_triggers.py` covers the run-lock and all three trigger types using a
  stub `train_fn`, not the real pipeline (keeps tests fast and deterministic).

### Common Patterns
- Every step here is a plain function, not a class — `pipeline.py` is the only place that wires
  them together; don't add pipeline orchestration logic inside `train.py`/`validate.py`/etc.

## Dependencies

### Internal
- `recom_poc.stores.feature_store.FeatureStore`
- `recom_poc.stores.model_registry.ModelRegistry`
- `recom_poc.dsl.SchemaConfig` / `load_schema_config` (Layer 1 schema DSL)

### External
- `scikit-learn` (`LogisticRegression`, `StandardScaler`, `Pipeline`)
- `numpy` (synthetic data generation, MF)
- `joblib` (model serialization)
- `apscheduler` (`scheduler.py`)

<!-- MANUAL: Any manually added notes below this line are preserved on regeneration -->
