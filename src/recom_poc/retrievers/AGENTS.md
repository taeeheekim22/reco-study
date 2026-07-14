<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-07-14 | Updated: 2026-07-14 -->

# retrievers

## Purpose

Candidate Generation's 3 retriever plugins, covering all 3 retriever categories from the source
SERVE doc: ② precompute+lookup (popularity, item-cf) and ① embedding+ANN (MF+FAISS). Each
returns raw, uncalibrated `(item_id, raw_score)` pairs — `adapters/result_adapter.py` handles
score calibration and merging.

## Key Files

| File | Description |
|------|-------------|
| `base.py` | `Retriever` Protocol: `retrieve(ctx, top_n, excluded_ids=frozenset()) -> list[tuple[str, float]]` |
| `popularity.py` | Redis/feature-store top-N lookup, no inference |
| `item_cf.py` | Item-item neighbor lookup seeded by the user's recent items, no inference |
| `mf_ann.py` | FAISS ANN search over MF-trained item vectors; falls back to numpy brute-force cosine search if `faiss-cpu` is unavailable |

## For AI Agents

### Working In This Directory
- `excluded_ids` is the pre-filter pushdown mechanism (hard constraints: out-of-stock,
  age-restriction) — every retriever fetches `top_n + len(excluded_ids)` raw candidates from
  its backing store *before* filtering, so exclusion doesn't starve the final `top_n` result.
  If you add a new retriever, follow this same fetch-extra-then-filter-then-truncate pattern;
  don't just filter after truncating to `top_n` (that under-fills the response).
- `mf_ann.py` caches its FAISS index keyed by the exact tuple of item ids seen last
  (`_built_for_ids`) and rebuilds only when the catalog changes — don't add per-request index
  rebuilding.
- `CandidateGenerationStage.warm_up()` calls `_ensure_index()` on any retriever that has it, at
  server startup, to avoid a cold-start latency spike on the first real request.

### Testing Requirements
- `tests/test_retrievers.py` — each retriever is tested in isolation against a small
  `seeded_feature_store` fixture (see `tests/AGENTS.md`), including an explicit
  `excluded_ids` pushdown test for `mf_ann`.

### Common Patterns
- Retrievers never raise on missing data (unknown user, empty catalog) — they return `[]`.
  `candidate_generation.py` treats a raised exception (not an empty list) as a
  timeout/failure signal for the fallback path, so don't conflate "no results" with "failed".

## Dependencies

### Internal
- `recom_poc.stores.feature_store.FeatureStore`
- `recom_poc.schemas.RequestContext`

### External
- `mf_ann.py`: `faiss` (optional, numpy fallback), `numpy`

<!-- MANUAL: Any manually added notes below this line are preserved on regeneration -->
