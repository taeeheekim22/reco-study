---
title: Multi-stage Recommendation Server — Python Implementation
status: approved (user explicitly authorized /autopilot execution in the requesting turn)
created: 2026-07-14
sources: internal architecture reference docs (serving-pipeline and training-pipeline design
  notes); not included in this repo, referenced here only as design context
---

# Multi-stage Recommendation Server — Plan

## 0. Requirements Summary

Build a Python implementation of a multi-stage recommendation system described in the two source
architecture references above, scoped strictly to what those two documents cover:
a **serving pipeline (SERVE)** and a **training pipeline (TRAIN)**. Out of scope (per the source
docs' own exclusions): A/B assignment statistics/dashboards, simulators, large-scale HPO tuning.

This is explicitly a **PoC** (`recom-poc` project, currently empty). The source docs recommend Go
for the serving executor for latency reasons, but explicitly list Python as viable "for
prototype/low-traffic" (§9-2) — which matches this PoC's purpose, and the user has directed Python.

### SERVE pipeline (from doc 1)
- One request → 5 in-process stages → recommendation list. p99 < 200ms target (not enforced in PoC,
  but architecture must not preclude it).
- Stages: **Candidate Generation → Filtering → Ranking → Re-ranking → Post-processing (Business Rules)**.
- Stages assemble in a single process (`executor`); network calls are reserved for heavy/shared
  resources (model inference, search index, features) — not stage-to-stage hops.
- All stage components implement one common plugin contract: `run(candidates: CandidateSet, ctx: RequestContext) -> CandidateSet`.
- `CandidateSet`: item ID list + minimal cross-stage features/score (no full objects).
- `RequestContext`: user/context feature handles, experiment variant, DSL params, deadline.
- Heterogeneous retriever/model outputs are normalized to `CandidateSet` via a **Result Adapter**
  layer (retriever adapter, feature adapter, score adapter, response adapter) — this is the seam
  that keeps the core pipeline logic unchanged when sources are added/swapped.
- Under-filling defense: pre-filter pushdown (hard constraints) + over-fetch (K×N) at candidate
  generation + backfill (popularity fallback) if still short.
- New stage combinations must be creatable via DSL config, without code deploy.

### TRAIN pipeline (from doc 2)
- Feature + label → train/validate model → register deployable model.
- Reproducibility is the core requirement: one training run = (code + data snapshot + config +
  score + artifact) recorded together.
- Standard step interface: `config` (data window, feature list, hyperparams, split ratio) +
  `Model Signature` (input feature schema == serving Rank-stage feature schema, to prevent skew).
- Stages: **dataset prep → train → validate (gate) → package → register**.
- Automatic retraining scheduler: cron trigger, data-freshness trigger, performance-degradation
  trigger; guardrails: no concurrent runs, min retrain interval, gate blocks bad registrations.
- Offline metrics: Recall@K, Precision@K, NDCG@K, MAP, diversity/coverage; gate = champion + N%
  (PoC: concrete threshold chosen below, since source doc leaves this as a placeholder).

### SERVE↔TRAIN contract (skew prevention — both docs converge here)
- Feature schema used at training time (Model Signature) **must equal** the schema the serving
  Rank stage queries at runtime. This is enforced in code via one shared Pydantic schema module,
  not duplicated definitions.
- Model Registry entry (version + stage) is the single handoff point: trained/validated model →
  registry → serving executor picks up the pointer (hot-swap, no redeploy).

## 1. Gaps Resolved for This PoC

The source docs are v0 architecture drafts with many open decisions ("PoC로 확정", "N%"
placeholders, stack candidates without a final pick). This plan makes concrete choices so the PoC
is buildable, staying inside SERVE/TRAIN scope only:

| Decision | Choice | Why |
|---|---|---|
| Serving API | FastAPI (REST) | Doc §9-1 lists REST as a candidate; Python-native, fastest to a working PoC over gRPC |
| Executor runtime | In-process Python | Doc §9-2 explicitly names Python for "prototype/low-traffic"; matches PoC purpose |
| Retrievers implemented (subset of doc §3-1's 8 types) | Popularity (② precompute+lookup), Item-CF (② precompute+lookup), MF+ANN (① embedding+ANN) | Covers all 3 doc-defined retriever categories (①②③ analog — MF stands in for the online-inference-lite case since a full Two-tower/Sequential model is out of PoC scope) with the least infra |
| ANN index | FAISS (faiss-cpu) | Doc §9-3 ★ candidate, pure-Python-installable, no external service needed |
| Feature/cache store | Redis via Docker Compose | Doc §9-4/§9-6 ★ candidate; Docker confirmed available locally, avoids external managed dependency |
| Model registry | SQLite-backed local registry (version, stage, metrics, artifact path) | Stands in for MLflow Registry (doc §3 TRAIN); avoids standing up MLflow for a PoC |
| Model execution server | In-process model-serving module (not a separate Triton service) | Full Triton stands up an external GPU-serving stack; out of proportion for PoC. Interface is designed so it could be swapped for a real Triton/gRPC client later (adapter boundary, per doc §2-1) |
| Orchestrator (training) | APScheduler (in-process cron/interval + manual trigger) | Stands in for Argo Workflows; sufficient to demonstrate the 3 trigger types (cron, data-freshness, perf-degradation) without a K8s cluster |
| Training gate threshold | Recall@10 must be ≥ baseline (Popularity) Recall@10, else block registration | Concrete stand-in for doc's "N%" placeholder |
| Data | Synthetic user-item interaction log generator (deterministic seed) | No access to real production logs from this PoC environment |
| Experiment routing | Deterministic hash-based router (doc §9-7 ★) | Simplest to implement, matches doc recommendation |

## 2. Package Layout

```
recom-poc/
  pyproject.toml                 # uv-managed, Python 3.14
  docker-compose.yml             # redis service
  README.md
  src/recom_poc/
    schemas.py                   # CandidateSet, RequestContext, FeatureVector, ModelSignature (pydantic)
    dsl.py                       # DSL config model + loader (yaml -> pipeline definition)
    config/pipeline.yaml         # default stage composition + params
    executor.py                  # in-process executor: loads DSL, runs stage chain, timeout/fallback per stage
    stages/
      base.py                   # Stage protocol: run(candidates, ctx) -> CandidateSet
      candidate_generation.py    # runs retrievers in parallel, merges via adapters
      filtering.py               # pre-filter pushdown + post-filter (stockout/age/dedup)
      ranking.py                 # calls model-serving module for scores
      reranking.py               # MMR diversity + new-item boost
      postprocessing.py          # pin/block lists, fixed slots
    retrievers/
      base.py
      popularity.py              # Redis top-N lookup
      item_cf.py                 # Redis item-item neighbor lookup
      mf_ann.py                  # FAISS ANN over MF-trained item/user vectors
    adapters/
      result_adapter.py          # retriever/feature/score/response adapters -> CandidateSet normalization
    stores/
      feature_store.py           # Redis client wrapper (with in-memory fallback for tests)
      model_registry.py          # SQLite registry: register/get/promote/list versions
      cache.py                   # Redis-backed result/feature cache with TTL
    serving/
      api.py                     # FastAPI: POST /recommend, GET /healthz
      model_server.py            # in-process inference module (loads registered model artifacts)
      router.py                  # hash-based experiment variant routing
    training/
      data.py                    # synthetic interaction log generator + point-in-time join
      train.py                   # trains popularity / item-cf / MF models
      validate.py                # Recall@K, Precision@K, NDCG@K, MAP + gate check
      package.py                 # writes model artifact + Model Signature to disk
      register.py                # registers packaged model into model_registry (gate enforced)
      scheduler.py                # APScheduler: cron / data-freshness / perf-degradation triggers, run-lock
      pipeline.py                 # orchestrates data -> train -> validate -> package -> register
    common/
      logging.py
      config.py                   # settings (env-driven: redis url, sqlite path, etc.)
    cli.py                        # typer CLI: `recom-poc train`, `recom-poc serve`, `recom-poc evaluate`
  tests/
    test_schemas.py
    test_executor.py
    test_retrievers.py
    test_filtering_fallback.py
    test_training_pipeline.py
    test_scheduler_triggers.py
    test_api.py                   # FastAPI TestClient: /recommend end-to-end against seeded data
  scripts/
    seed_data.py                  # generates synthetic data + runs initial training so /recommend works out of the box
  AGENTS.md                       # generated by /deepinit after implementation (final step of this plan)
```

*(Note: this is the original scaffolding plan. The serving layer was later migrated from FastAPI to
gRPC, and `ModelSignature` was later replaced by a two-layer DSL — see `explain_kr.md` for both
decisions and their rationale. Sections above are kept as originally written since later docs cite
them by number.)*

## 3. Acceptance Criteria (testable)

1. `POST /recommend {"user_id": "...", "k": 10}` returns a JSON list of ≤10 item IDs with scores
   and `serving_metadata` (variant, stages traversed, latency per stage) — verified by
   `tests/test_api.py` using FastAPI `TestClient`.
2. Candidate generation runs all 3 configured retrievers (popularity, item-cf, mf_ann) in parallel
   (via `asyncio.gather` or thread pool) and merges results into one `CandidateSet` — verified by a
   unit test asserting all 3 retriever sources appear in `source` tags of the merged set.
3. If a retriever times out or errors, the pipeline falls back to the popularity retriever's
   results rather than returning an empty candidate set — verified by injecting a forced failure
   into `item_cf`/`mf_ann` in a test and asserting the response is still non-empty.
4. Filtering pushes hard constraints (out-of-stock, age-restricted) down as pre-filter parameters
   to retrievers, and applies soft constraints (recently purchased, duplicate) as post-filter —
   verified by a test with a seeded out-of-stock item that never appears in results, and a
   recently-purchased item that is excluded only by post-filter (i.e. present in raw candidates,
   absent from final response).
5. New stage compositions (e.g., disabling re-ranking, changing top-K) are achievable by editing
   `config/pipeline.yaml` alone — no code changes — verified by a test that loads two different
   YAML configs and asserts different stage sets execute.
6. `recom-poc train` runs dataset prep → train → validate → package → register end-to-end and
   writes a new version row into the SQLite model registry with status `staged` or `blocked`
   depending on whether it passes the Recall@10 gate — verified by
   `tests/test_training_pipeline.py`.
7. A model that fails the gate (Recall@10 below baseline) is never promoted to `production` stage
   in the registry, and the serving `model_server` continues using the last `production` version —
   verified by a test that forces a bad training run and asserts the registry pointer is unchanged.
8. The scheduler (`training/scheduler.py`) exposes all three trigger types (cron, data-freshness,
   performance-degradation) as callable/testable functions, with a run-lock preventing concurrent
   executions — verified by a test that fires two triggers concurrently and asserts only one
   training run executes.
9. The Model Signature recorded at training time and the feature schema queried by the serving
   Ranking stage come from the same Pydantic model (no duplicated schema definitions) — verified by
   a static test importing both call sites and asserting they reference the same class.
10. `scripts/seed_data.py` run once from a clean checkout brings the system to a working state:
    Redis populated, an initial model trained/registered/promoted to production, and
    `POST /recommend` returns non-empty results — this is the primary end-to-end verification path.

## 4. Implementation Steps

1. **Project scaffolding**: `uv init`, `pyproject.toml` with deps (fastapi, uvicorn, pydantic,
   redis, faiss-cpu, apscheduler, typer, numpy, scikit-learn, pytest, httpx). `docker-compose.yml`
   for Redis.
2. **Schemas & DSL** (`schemas.py`, `dsl.py`, `config/pipeline.yaml`): define `CandidateSet`,
   `RequestContext`, `FeatureVector`, `ModelSignature` first — everything else depends on these
   contracts.
3. **Stores** (`stores/`): Redis feature store + cache wrapper, SQLite model registry.
4. **Training pipeline** (`training/`): synthetic data generator → train (popularity, item-cf, MF)
   → validate/gate → package → register. Must run standalone and populate Redis + registry before
   serving can work.
5. **Retrievers & adapters** (`retrievers/`, `adapters/`): implement against the stores populated
   in step 4.
6. **Executor & stages** (`executor.py`, `stages/`): wire candidate generation → filtering →
   ranking → re-ranking → post-processing per the DSL config.
7. **Serving API** (`serving/`): FastAPI app exposing `/recommend` and `/healthz`, hash-based
   experiment router, in-process model server reading from the registry's `production` pointer.
8. **Scheduler** (`training/scheduler.py`): wrap the training pipeline with APScheduler triggers +
   run-lock.
9. **CLI** (`cli.py`): `train`, `serve`, `evaluate` commands tying everything together.
10. **Seed script** (`scripts/seed_data.py`) + **tests** (`tests/`): make the whole thing runnable
    and verifiable from a clean checkout.
11. **Docs**: brief `README.md` (how to run), and after implementation is verified, run `/deepinit`
    to generate hierarchical `AGENTS.md`.

## 5. Risks and Mitigations

| Risk | Mitigation |
|---|---|
| FAISS install issues on this machine/arch | Fall back to `numpy`-based brute-force cosine kNN behind the same retriever interface if `faiss-cpu` fails to install |
| Redis dependency makes tests flaky/slow | Stores support an in-memory fallback backend selected via config, used by default in `pytest` runs; Docker Redis used for the seed/serving path |
| Scope creep toward building real Triton/Argo/MLflow integration | Explicitly out of scope per this plan (§1 table) — interfaces are adapter-shaped so real integrations can replace stubs later without changing stage code |
| "PoC로 확정" ambiguity in source docs reintroduces indecision during build | This plan's §1 table is the single source of truth for PoC-time decisions; do not re-derive from the source docs during implementation |
| Synthetic data not representative enough for meaningful Recall@K gate | Gate threshold is relative (must beat popularity baseline), not an absolute business metric — makes the test meaningful without real data |

## 6. Verification Steps

1. `uv run pytest` — all unit/integration tests pass (acceptance criteria 1–9).
2. `uv run python scripts/seed_data.py && uv run recom-poc serve` then
   `curl -X POST localhost:8000/recommend -d '{"user_id":"u1","k":10}'` returns a populated
   response (acceptance criterion 10).
3. `docker compose up -d redis` succeeds and `recom-poc train` completes end-to-end against it.
4. Manually edit `config/pipeline.yaml` to disable re-ranking and confirm `/recommend` output
   changes accordingly without a code change/restart-only reload.

## 7. Post-implementation

Once the above is implemented and verified, run `/deepinit` to analyze the resulting project
structure and generate hierarchical `AGENTS.md` documentation, per the user's original request.
