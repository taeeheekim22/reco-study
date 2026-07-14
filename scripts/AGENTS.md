<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-07-14 | Updated: 2026-07-14 -->

# scripts

## Purpose

Operational scripts that aren't part of the installable package.

## Key Files

| File | Description |
|------|-------------|
| `seed_data.py` | Brings a clean checkout to a working state: starts Redis via `docker compose up -d redis`, waits for health, then runs `training.pipeline.run_full_training_pipeline()` once |
| `gen_proto.py` | Regenerates gRPC stubs from `proto/recom_poc.proto` into `src/recom_poc/serving/pb/`, patching a `grpc_tools.protoc` codegen quirk (bare import) that breaks once the generated files live in a package |

## For AI Agents

### Working In This Directory
- `seed_data.py` must start real Docker Redis (not the in-memory fallback) — the whole point is
  that a separately-launched `uv run recom-poc serve` process can see the same seeded data,
  which only works if it's actually in Redis, not this script's own process memory.
- Uses `subprocess.run([...])` with list-form args, no `shell=True`, no user input reaching the
  command — keep it that way (confirmed clean in the Phase 4 security review).
- Always regenerate stubs via `uv run python scripts/gen_proto.py`, never call
  `grpc_tools.protoc` directly — the script's post-generation import patch
  (`import recom_poc_pb2` → `from . import recom_poc_pb2`) is required for the generated
  `_pb2_grpc.py` to import correctly from inside the `serving.pb` package.

<!-- MANUAL: Any manually added notes below this line are preserved on regeneration -->
