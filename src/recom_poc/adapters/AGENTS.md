<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-07-14 | Updated: 2026-07-14 -->

# adapters

## Purpose

Result Adapter layer (source doc §2-3): normalizes each retriever's raw, incomparable-scale
output into a common `CandidateSet`, and merges multiple sources' normalized sets into one.
This is the seam that keeps `stages/candidate_generation.py` and everything downstream ignorant
of which retrievers exist or how their raw scores are shaped.

## Key Files

| File | Description |
|------|-------------|
| `result_adapter.py` | `normalize_retriever_output()` (min-max score calibration per source) + `merge()` (best-scoring source per item) |

## For AI Agents

### Working In This Directory
- Degenerate span handling matters: if a retriever returns a single candidate or all-equal
  scores, min-max calibration (`(s-lo)/(hi-lo)`) would divide by ~1.0 with `s-lo=0`, making
  every item score `0.0` and therefore auto-lose in `merge()` against any other source. This
  file scores that case as `1.0` (maximally relevant) instead — a real bug caught in Phase 4
  code review. Don't reintroduce the naive division without this guard.
- `merge()` keeps exactly one `Candidate` per `item_id` (the best-scoring source's), not a
  weighted combination — if you need per-source score blending instead of "winner take all",
  that's a deliberate design change, not a bug fix.
- Retriever `weight` (from `dsl.RetrieverConfig`) is applied by
  `stages/candidate_generation.py` *before* calling `merge()`, not inside this module — this
  module only calibrates and merges.

### Testing Requirements
- Exercised indirectly via `tests/test_executor.py::test_candidate_generation_merges_all_configured_sources`.
  Add direct unit tests here if you change the calibration or merge logic itself.

## Dependencies

### Internal
- `recom_poc.schemas.Candidate` / `CandidateSet`

<!-- MANUAL: Any manually added notes below this line are preserved on regeneration -->
