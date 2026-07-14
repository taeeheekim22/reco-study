# recom-poc

Multi-stage recommendation server PoC: a gRPC serving pipeline (Candidate Generation →
Filtering → Ranking → Re-ranking → Post-processing) plus a training pipeline (data → train →
validate → package → register), connected by a two-layer, hot-reloadable, version-controlled
DSL. See `AGENTS.md` for a full directory-by-directory breakdown, `docs/design-plan.md` for the
original design plan and acceptance criteria, and `explain_kr.md` / `flow.md` /
`serve_pipeline_kr.md` / `train_pipeline_kr.md` for detailed (Korean) design and pipeline
walkthroughs.

## Quick start

```bash
docker compose up -d redis
uv run python scripts/seed_data.py   # seeds Redis + trains/registers an initial model
uv run recom-poc serve                # starts the gRPC server on :50051
```

In another terminal:

```bash
grpcurl -plaintext -d '{"user_id":"user_0","k":10}' localhost:50051 recom_poc.RecommendationService/Recommend
```

Run the test suite (no Docker/Redis required — everything falls back to in-memory stores):

```bash
uv run pytest
```

## This is a PoC — known scope limits

- **No authentication/TLS.** The gRPC server binds `0.0.0.0` in plaintext with no auth
  interceptor, and Redis runs without a password. This is intentional for local development —
  do not expose either beyond localhost without adding TLS, an auth interceptor, and a Redis
  password first.
- **Model artifacts are loaded via `joblib` (pickle-based).** `serving/model_server.py` only ever
  loads artifact paths recorded by this project's own training pipeline in the model registry —
  never a path derived from a request. Treat `data/` (the SQLite registry + artifact files) as a
  trust boundary: only load a registry/artifact directory you trust.
