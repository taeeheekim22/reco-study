<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-07-14 | Updated: 2026-07-14 -->

# common

## Purpose

Cross-cutting helpers used by every other subpackage: settings and logging.

## Key Files

| File | Description |
|------|-------------|
| `config.py` | `Settings` (pydantic-settings, `RECOM_POC_` env prefix) + module-level `settings` singleton — Redis URL, in-memory-store toggle, SQLite path, latency budget, gate metric name |
| `logging.py` | `get_logger(name)` — stdlib logging with a consistent stream formatter, idempotent handler attachment |

## For AI Agents

### Working In This Directory
- `settings` is a module-level singleton instantiated at import time — tests that need
  different values should pass explicit constructor args to `FeatureStore`/`ModelRegistry`/etc.
  rather than mutating `settings` globally (mutating it would leak across tests).
- All env vars are prefixed `RECOM_POC_` (e.g. `RECOM_POC_USE_IN_MEMORY_STORE=true`).

<!-- MANUAL: Any manually added notes below this line are preserved on regeneration -->
