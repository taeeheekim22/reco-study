<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-07-14 | Updated: 2026-07-14 -->

# stages

## Purpose

The 5 SERVE pipeline stages: Candidate Generation → Filtering → Ranking → Re-ranking →
Post-processing. `executor.py` (parent package) builds one instance of each enabled stage from
`config/pipeline.yaml` and runs them in sequence per request.

## Key Files

| File | Description |
|------|-------------|
| `base.py` | `Stage` Protocol: `run(candidates, ctx) -> CandidateSet` |
| `candidate_generation.py` | Runs the 3 retrievers in parallel (`ThreadPoolExecutor`), computes hard-constraint pushdown exclusions, applies retriever weights, merges via `adapters/result_adapter.py`, backfills to popularity if the merge is empty |
| `filtering.py` | Re-checks hard constraints (out-of-stock/age) as a defense-in-depth backstop, then applies soft constraints (recently-purchased) and dedup |
| `ranking.py` | Queries `stores/feature_store.py`'s `RANKING_FEATURE_NAMES` per candidate, calls `serving/model_server.py` for a score |
| `reranking.py` | New-item score boost + category-diversity (MMR-style) re-ordering |
| `postprocessing.py` | Pin/block lists; **also does the final truncation to `ctx.k`**, preserving pin order |

## For AI Agents

### Working In This Directory
- **Ordering-sensitive bug class**: `postprocessing.py` truncates to `ctx.k` itself and places
  pinned items first *by explicit position*, not score. `executor.py`'s final step is
  `truncate()` (slice only, no re-sort) specifically so this ordering survives. If you add a
  new stage after Post-processing, or change the executor's final step back to `top_k()`, you
  will silently break pinned-item placement — this exact bug was found and fixed via Phase 4
  code review (`tests/test_executor.py::test_pinned_item_survives_final_truncation` is the
  regression test).
- `candidate_generation.py`'s hard-exclusion computation (`_compute_hard_excluded_ids`) is
  shared logic — `filtering.py` re-derives the same out-of-stock/age check independently
  on purpose (pushdown for efficiency + a correctness backstop), so if you add a new hard
  constraint, update both places.
- Retrievers accept `excluded_ids: frozenset[str]` as their third argument now (pushdown) —
  see `retrievers/AGENTS.md`. Any new retriever registered in `candidate_generation.py`'s
  `_registry` must honor this parameter, not just accept it silently.

### Testing Requirements
- `tests/test_executor.py`, `tests/test_filtering_fallback.py` cover this directory.
- Timeout/fallback and pre/post-filter split tests deliberately use small, controlled inputs
  (not the full seeded dataset) so behavior is deterministic — follow that pattern for new tests.

### Common Patterns
- Every stage reads `time.monotonic()` at entry/exit and writes
  `ctx.stage_latencies_ms[self.name]` — keep this in any new/modified stage for the
  `serving_metadata.stage_latencies_ms` API contract.
- Stages that skip/fall back append a string to `ctx.fallbacks_triggered` (format:
  `"retriever:{name}"`, `"candidate_generation:backfill"`) — keep this format if adding new
  fallback paths, since it's asserted on directly in tests.

## Dependencies

### Internal
- `recom_poc.schemas` (CandidateSet/RequestContext/Candidate)
- `recom_poc.dsl.StageConfig`
- `recom_poc.retrievers.*`, `recom_poc.adapters.result_adapter` (candidate_generation only)
- `recom_poc.serving.model_server.ModelServer` (ranking only)
- `recom_poc.stores.feature_store.FeatureStore`

<!-- MANUAL: Any manually added notes below this line are preserved on regeneration -->
